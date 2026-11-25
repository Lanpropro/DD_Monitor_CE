"""Choose which wall rooms retain rolling replay caches."""

from PySide6.QtCore import QRectF, QTimer, Qt
from PySide6.QtGui import QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from . import images, theme
from .corner_geometry import continuous_path
from .image_workers import frame_image
from .room_choice import RoomChoice
from .settings_window import SettingsTitleBar
from .ui import ActionButton, StepperControl, page_header


class ReplaySelection(QDialog):
    def __init__(self, parent, rooms, selected, minutes):
        super().__init__(parent, Qt.Dialog | Qt.FramelessWindowHint)
        self.setWindowTitle('直播回放')
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setProperty('customControlSurface', True)
        height = 480 if len(rooms) > 2 else 390
        self.resize(420, min(height, self.screen().availableGeometry().height() - 48))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 14)
        outer.setSpacing(10)
        titlebar = SettingsTitleBar(self)
        titlebar.row.setContentsMargins(0, 0, 0, 0)
        titlebar.breadcrumb.hide()
        titlebar.row.takeAt(1)
        titlebar.row.insertLayout(0, page_header('直播回放', '点击画面勾选要缓存的直播，确认后开始。'), 1)
        titlebar.close_button.setAccessibleName('关闭直播回放')
        titlebar.close_button.setToolTip('关闭直播回放')
        titlebar.row.setAlignment(titlebar.close_button, Qt.AlignTop)
        outer.addWidget(titlebar)
        scroll = QScrollArea(self, widgetResizable=True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        items = QWidget()
        items.setAutoFillBackground(False)
        layout = QGridLayout(items)
        layout.setContentsMargins(0, 0, 0, 2)
        layout.setSpacing(8)
        layout.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.checks = {}
        self._frames = {}
        for index, (room_id, tile) in enumerate(rooms.items()):
            room = tile.room
            name = str(room.get('uname') or room_id)
            cover = (tile._cover_source or images.load_cached_image(room.get('cover_url', ''), 'covers')
                     or images.load_room_cover(room_id) or QPixmap())
            check = RoomChoice(room, name, index, None, items, preview=cover)
            check.setChecked(room_id in selected)
            layout.addWidget(check, index // 2, index % 2)
            self.checks[room_id] = check
            if cover.isNull() and (player := parent.players.get(tile)) is not None:
                if (frame := player.request_video_frame()) is not None:
                    self._frames[check] = frame
        if not rooms:
            layout.addWidget(QLabel('当前画面墙没有开播的直播间'))
        scroll.setWidget(items)
        outer.addWidget(scroll, 1)

        duration = QHBoxLayout()
        text = QLabel('每路缓存时长')
        duration.addWidget(text, 1)
        self.minutes = QSpinBox()
        self.minutes.setRange(1, 60)
        self.minutes.setValue(minutes)
        self.minutes.setAccessibleName('每路缓存时长')
        text.setBuddy(self.minutes)
        duration.addWidget(StepperControl(self.minutes))
        duration.addWidget(QLabel('分钟'))
        outer.addLayout(duration)
        hint = QLabel('确认后，点直播格控制栏上的回放图标打开时间轴。每路会额外拉取一个直播流到临时目录。'
                      '取消勾选或将主播下墙会清理缓存。',
                      wordWrap=True, objectName='SettingsHint')
        outer.addWidget(hint)
        controls = QHBoxLayout()
        controls.addStretch()
        cancel = ActionButton('取消', self)
        confirm = ActionButton('确认', self)
        confirm.setObjectName('PrimaryButton')
        confirm.setDefault(True)
        cancel.clicked.connect(self.reject)
        confirm.clicked.connect(self.accept)
        controls.addWidget(cancel)
        controls.addWidget(confirm)
        outer.addLayout(controls)
        if self._frames:
            self._preview_timer = QTimer(self, interval=100)
            self._preview_timer.timeout.connect(self._show_frames)
            self.finished.connect(self._preview_timer.stop)
            self._preview_timer.start()

    def _show_frames(self):
        for check, frame in tuple(self._frames.items()):
            if not frame.done():
                continue
            del self._frames[check]
            try:
                result = frame.result()
                image = frame_image(result)
                if not image.isNull():
                    check.set_preview(QPixmap.fromImage(image))
            except (KeyError, OSError, RuntimeError, TypeError, ValueError):
                continue
        if not self._frames:
            self._preview_timer.stop()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        path = continuous_path(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 22)
        painter.fillPath(path, theme.qcolor(theme.BG))
        painter.setPen(QPen(theme.qcolor(theme.BORDER_STRONG), 1))
        painter.drawPath(path)

    def selected_rooms(self):
        return tuple(room_id for room_id, check in self.checks.items() if check.isChecked())
