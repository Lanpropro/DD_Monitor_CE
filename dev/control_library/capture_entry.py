"""Local recording and instant replay interaction study. No recorder or player."""
from time import monotonic

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget, QWidgetAction

from ddm import playback_material, theme
from ddm.playback_controls import RecordingButton, TileButton
from ddm.settings_layout import SettingsSection
from ddm.settings_material import DEFAULTS
from ddm.tile_widgets import Tile
from ddm.ui import AnimatedMenu, SegmentedControl, SettingsSlider, SettingsValueLabel, ToggleSwitch


class SaveClipButton(TileButton):
    def __init__(self):
        super().__init__()
        self.setObjectName('TileCtrl')
        self.setProperty('tileButton', True)
        self.setFixedSize(26, 26)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName('保存即时回放片段')
        self.setToolTip('保存最近 3 分钟，继续缓存')

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as painter:
            self._scale_press(painter)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(theme.qcolor(theme.ACCENT), 2, Qt.SolidLine, Qt.RoundCap))
            for y in (8, 18):
                painter.drawEllipse(QPointF(8, y), 2.8, 2.8)
            painter.drawLine(QPointF(10, 9.5), QPointF(20, 19))
            painter.drawLine(QPointF(10, 16.5), QPointF(20, 7))


class CaptureActionButton(RecordingButton):
    def _paint_button(self, painter, option):
        painter.save()
        self._scale_press(painter)
        rect = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        playback_material.paint_playback_popup(self, painter, rect, rect.height() / 2)
        painter.restore()
        super()._paint_button(painter, option)


class CaptureChevron(QWidget):
    def __init__(self, button):
        super().__init__(button)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, event):
        button = self.parentWidget()
        color = button.palette().buttonText().color()
        if button.property('replayOnly'):
            color = theme.qcolor(theme.ACCENT)
        elif button.property('recording'):
            color = theme.qcolor(theme.ERROR)
        x = (self.width() + button.fontMetrics().horizontalAdvance(button.text().rstrip())) / 2 + 1
        y = self.height() / 2
        arrow = QPainterPath(QPointF(x - 2, y - 4))
        arrow.lineTo(x + 2, y)
        arrow.lineTo(x - 2, y + 4)
        with QPainter(self) as painter:
            button._scale_press(painter)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(color, 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPath(arrow)


class CaptureTile(Tile):
    # The real tile refreshes its label on resize as well as on state changes.
    combined = True
    replay_only = False
    keep_top_actions = False

    def set_controls_visible(self, visible):
        if self.keep_top_actions and not visible:
            self._control_hover_timer.stop()
            self._set_control_hover(None)
            return
        super().set_controls_visible(visible)

    def _update_recording_button(self, *, layout=True):
        super()._update_recording_button(layout=False)
        button = self.recording_button
        label = '● IR' if self._recording_state == 'cache' else '● REC'
        # Reserve one em for the painted arrow in both REC and IR labels.
        button.setText(label + ('\u2003' if self.combined else ''))
        normal = 72 if self.combined else 64
        button.setFixedWidth(56 if self.width() < 320 else normal)
        if not hasattr(self, 'chevron'):
            self.chevron = CaptureChevron(button)
        self.chevron.setGeometry(button.rect())
        self.chevron.setVisible(self.combined)
        self.chevron.update()
        if layout:
            self._layout_bottom_controls()


class CaptureEntry(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedWidth(620)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        section = SettingsSection('试用设置')
        controls = QHBoxLayout()
        controls.setSpacing(10)
        self.record_switch = ToggleSwitch('启用录制功能')
        self.replay_switch = ToggleSwitch('启用即时回放')
        for switch in (self.record_switch, self.replay_switch):
            switch.setChecked(True)
            controls.addWidget(QLabel(switch.accessibleName()))
            controls.addWidget(switch)
            controls.addStretch()
            switch.toggled.connect(self.apply_settings)
        self.size_control = SegmentedControl([('wide', '宽格'), ('narrow', '窄格')], 'wide')
        controls.addWidget(self.size_control)
        section.grid.addLayout(controls, 0, 0, 1, 2)
        opacity_row = QHBoxLayout()
        self.opacity = SettingsSlider()
        self.opacity.setRange(0, 100)
        self.opacity.setValue(DEFAULTS['settings_glass_opacity'])
        self.opacity.setAccessibleName('控制栏弹窗底色不透明度')
        self.opacity_value = SettingsValueLabel()
        opacity_row.addWidget(QLabel(self.opacity.accessibleName()))
        opacity_row.addStretch()
        opacity_row.addWidget(self.opacity)
        opacity_row.addWidget(self.opacity_value)
        section.grid.addLayout(opacity_row, 1, 0, 1, 2)
        layout.addWidget(section)

        self.tile = CaptureTile(dict(room_id='10001', uname='示例直播间', live=True,
                                     muted=False, volume=40), self)
        self.tile.setFixedSize(620, 220)
        self.tile.replay_button.show()
        self.tile.replay_button.clicked.connect(self.review)
        self.size_control.valueChanged.connect(self.resize_tile)
        self.save = SaveClipButton()
        bar = self.tile.bottom.layout()
        bar.insertWidget(bar.indexOf(self.tile.recording_button), self.save, 0, Qt.AlignVCenter)
        self.save.clicked.connect(self.save_clip)
        self.tile.recordingRequested.connect(self.open_actions)
        self.menu = AnimatedMenu(self.tile)
        self.menu.setWindowFlags(self.menu.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.menu.setAttribute(Qt.WA_TranslucentBackground)
        self.menu.setStyleSheet('QMenu { background: transparent; border: none; padding: 0; }'
                               'QMenu::item:selected { background: transparent; }')
        self.menu.hovered.connect(self.highlight_action)
        self.opacity.valueChanged.connect(self.sync_opacity)
        self.sync_opacity(self.opacity.value())
        self.menu.aboutToHide.connect(lambda: self.tile.recording_button.set_popup_open(False))
        layout.addWidget(self.tile, 0, Qt.AlignHCenter)
        self.feedback = QLabel()
        self.feedback.setObjectName('SettingsHint')
        self.feedback.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.feedback)

        self.timer = QTimer(self, interval=1000, timerType=Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.caching = False
        self.saved = 0
        self.apply_settings()

    def sync_opacity(self, value):
        self.opacity_value.setText(f'{value}%')
        self.settings = {'settings_glass_enabled': True, 'settings_glass_opacity': value}
        playback_material.sync_controls(self.tile, self.settings)
        self.menu.update()

    def resize_tile(self, size):
        self.tile.setFixedWidth(312 if size == 'narrow' else 620)

    def apply_settings(self):
        self.menu.hide()
        record = self.record_switch.isChecked()
        replay = self.replay_switch.isChecked()
        if not record:
            self.timer.stop()
        if not replay:
            self.caching = False
        self.tile.combined = record and replay
        self.tile.replay_only = replay and not record
        self.tile.set_recording_available(record or replay)
        self.sync()
        self.feedback.setText(self.tile.recording_button.toolTip() if record or replay
                              else '两项均已关闭，底栏隐藏录制入口。')

    def highlight_action(self, current):
        for action in self.menu.actions():
            action.defaultWidget().findChild(RecordingButton).set_popup_open(action == current)

    def add_capture_action(self, code, active, label, callback):
        action = QWidgetAction(self.menu)
        action.setText(label)
        item = CaptureActionButton(('■ ' if active else '● ') + code)
        item.setToolTip(label)
        item.setAccessibleName(label)
        item.setProperty('recording', active and code == 'REC')
        item.setProperty('replayOnly', active and code == 'IR')
        item.setObjectName('TileCtrl')
        item.setProperty('tileButton', True)
        item.setFixedSize(self.tile.recording_button.size())
        item.setCursor(Qt.PointingHandCursor)
        item.clicked.connect(action.trigger)
        row = QWidget()
        layout = QVBoxLayout(row)
        layout.setContentsMargins(0, 4 if self.menu.actions() else 0, 0, 0)
        layout.addWidget(item)
        action.setDefaultWidget(row)
        action.triggered.connect(callback)
        self.menu.addAction(action)

    def open_actions(self):
        if self.tile.combined:
            self.menu.clear()
            recording = self.timer.isActive()
            self.add_capture_action('REC', recording, '停止录制' if recording else '开始录制', self.toggle_record)
            self.add_capture_action('IR', self.caching, '关闭即时回放' if self.caching else '开启即时回放',
                                    self.toggle_replay)
            button = self.tile.recording_button
            button.set_popup_open(True)
            size = self.menu.sizeHint()
            left = (button.width() - size.width()) // 2
            target = button.mapToGlobal(QPoint(left, -size.height() - 5))
            self.menu.popup(target)
            # A keyboard or test activation can leave the pointer on another screen.
            if button.screen().availableGeometry().contains(QRect(target, self.menu.size())):
                self.menu.move(target)
        elif self.record_switch.isChecked():
            self.toggle_record()
        elif self.replay_switch.isChecked():
            self.toggle_replay()

    def toggle_record(self):
        if self.timer.isActive():
            self.timer.stop()
            self.feedback.setText('已停止录制')
        else:
            self.started = monotonic()
            self.timer.start()
            self.feedback.setText('已开始录制')
        self.sync()

    def toggle_replay(self):
        self.caching = not self.caching
        self.feedback.setText('点击剪刀保存最近 3 分钟，保存后继续缓存。' if self.caching else '已关闭即时回放')
        self.sync()

    def tick(self):
        minutes, seconds = divmod(int(monotonic() - self.started), 60)
        self.tile.set_recording_elapsed(f'{minutes:02d}:{seconds:02d}')

    def sync(self):
        recording = self.timer.isActive()
        self.save.setVisible(self.caching)
        self.tile.set_recording_state('record' if recording else 'cache' if self.caching else '')
        if recording:
            self.tick()
        else:
            self.tile.set_recording_elapsed('')
        if self.tile.combined:
            action = '点击选择录制或即时回放'
        elif self.tile.replay_only:
            action = '关闭即时回放' if self.caching else '开启即时回放'
        else:
            action = '停止录制' if recording else '开始录制'
        self.tile.recording_button.setToolTip(action)
        self.tile.recording_button.setAccessibleName(action)
        states = []
        if recording:
            states.append('录制中')
        if self.caching:
            states.append('即时回放缓存中')
        self.tile.set_status('  ·  '.join(states) or '播放格预览')

    def save_clip(self):
        self.saved += 1
        self.feedback.setText(f'已模拟保存 {self.saved} 个片段，继续缓存。')

    def review(self):
        self.tile.replay_button.setChecked(False)
        self.feedback.setText('这是直播回看入口，试样中不加载视频。')
