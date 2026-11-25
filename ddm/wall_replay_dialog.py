"""Select replay sources directly on a schematic of the current wall."""

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import (QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from . import theme
from .corner_geometry import continuous_path
from .pip_placement import fit_placement
from .settings_window import SettingsTitleBar
from .ui import ActionButton, ElidedLabel, StepperControl, page_header


class ReplayPaneChoice(QPushButton):
    def __init__(self, name, parent, *, available):
        super().__init__(parent, objectName='PipRoomChoice')
        self.setAutoDefault(False)
        self.setCheckable(available)
        self.setEnabled(available)
        if available:
            self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(name)
        self.setAccessibleName(name)
        self.label = ElidedLabel(name, self)
        self.label.setTextFormat(Qt.PlainText)
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.badge = QLabel('✓', self, objectName='PipChoiceBadge')
        self.badge.setAlignment(Qt.AlignCenter)
        self.badge.setFixedSize(16, 16)
        self.badge.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.toggled.connect(self._arrange)
        self._arrange()

    def _arrange(self):
        show_badge = self.isChecked() and self.width() >= 42 and self.height() >= 22
        self.badge.setVisible(show_badge)
        self.badge.move(self.width() - 19, 3)
        self.label.setGeometry(self.rect().adjusted(4, 0, -22 if show_badge else -4, 0))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange()


class ReplayWallPreview(QFrame):
    def __init__(self, parent):
        super().__init__(parent, objectName='PluginCard')
        self.setMinimumHeight(138)
        self.setAccessibleName('当前画面墙布局')
        self.cells = []

    def add_cell(self, text, rect, *, available=False):
        button = ReplayPaneChoice(text, self, available=available)
        self.cells.append((button, rect.getRect()))
        return button

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.cells:
            area = self.rect().adjusted(8, 8, -8, -8)
            if area.isValid():
                boxes, _scale = fit_placement([rect for _button, rect in self.cells], area)
                for (button, _rect), box in zip(self.cells, boxes):
                    button.setGeometry(box)


class ReplaySelection(QDialog):
    COMPACT_SIZE = QSize(424, 350)

    def __init__(self, parent, rooms, selected, minutes):
        super().__init__(parent, Qt.Dialog | Qt.FramelessWindowHint)
        self.setWindowTitle('直播回放')
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setProperty('customControlSurface', True)
        self.resize(self.COMPACT_SIZE)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(8)
        self.titlebar = SettingsTitleBar(self)
        self.titlebar.setMinimumHeight(42)
        row = self.titlebar.row
        row.setContentsMargins(0, 0, 0, 0)
        self.titlebar.breadcrumb.hide()
        row.takeAt(1)
        row.insertLayout(0, page_header('直播回放', '点击布局中的直播格，选择要缓存的直播。'), 1)
        close = self.titlebar.close_button
        close.setAccessibleName('关闭直播回放')
        close.setToolTip('关闭直播回放')
        row.setAlignment(close, Qt.AlignTop)
        outer.addWidget(self.titlebar)

        scroll = QScrollArea(self, widgetResizable=True, objectName='ReplayToolbarViewport')
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet('#ReplayToolbarViewport { background: transparent; border: none; }')
        scroll.viewport().setAutoFillBackground(False)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        scroll.setWidget(body)
        body.setAutoFillBackground(False)
        outer.addWidget(scroll, 1)

        self.checks = {}
        self.preview = ReplayWallPreview(body)
        self._add_wall_cells(parent.wall, rooms, selected)
        if self.preview.cells:
            layout.addWidget(self.preview, 1)
        else:
            self.preview.hide()
        if not rooms:
            layout.addWidget(QLabel('当前画面墙没有可缓存的直播', body, objectName='SettingsHint'))
        hidden = rooms.keys() - self.checks.keys()
        if hidden:
            layout.addWidget(QLabel('当前布局外', body, objectName='SectionLabel'))
            grid = QGridLayout()
            for index, room_id in enumerate(key for key in rooms if key in hidden):
                name = str(rooms[room_id].room.get('uname') or room_id)
                button = ReplayPaneChoice(name, body, available=True)
                button.setMinimumHeight(32)
                button.setChecked(room_id in selected)
                self.checks[room_id] = button
                grid.addWidget(button, index // 2, index % 2)
            layout.addLayout(grid)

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
        layout.addLayout(duration)
        hint = QLabel('确认后每路会额外拉取一个直播流用于缓存。点击直播格控制栏的回放图标打开时间轴，'
                      '取消勾选或下墙会清理缓存。',
                      wordWrap=True, objectName='SettingsHint')
        layout.addWidget(hint)

        controls = QHBoxLayout()
        controls.addStretch()
        cancel = ActionButton('取消', self)
        self.confirm = ActionButton('确认', self)
        self.confirm.setObjectName('PrimaryButton')
        self.confirm.setDefault(True)
        cancel.clicked.connect(self.reject)
        self.confirm.clicked.connect(self.accept)
        controls.addWidget(cancel)
        controls.addWidget(self.confirm)
        outer.addLayout(controls)

    def _add_wall_cells(self, wall, rooms, selected):
        for index, tile in enumerate(wall.tiles, 1):
            if tile.isHidden() or tile.property('pictureInPictureTemporary'):
                continue
            rect = QRect(tile.mapTo(wall, QPoint()), tile.size()).intersected(wall.rect())
            if rect.isEmpty():
                continue
            room_id = str(tile.room.get('room_id') or '')
            name = str(tile.room.get('uname') or room_id or '空格')
            available = rooms.get(room_id) is tile
            button = self.preview.add_cell(f'{index} · {name}', rect, available=available)
            if available:
                button.setChecked(room_id in selected)
                self.checks[room_id] = button
        for pane in wall.pane_danmaku.wall_widgets():
            if not pane.isHidden() and wall.isAncestorOf(pane):
                rect = QRect(pane.mapTo(wall, QPoint()), pane.size()).intersected(wall.rect())
                if not rect.isEmpty():
                    self.preview.add_cell('弹幕', rect)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        path = continuous_path(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 22)
        painter.fillPath(path, theme.qcolor(theme.BG))
        painter.setPen(QPen(theme.qcolor(theme.BORDER_STRONG), 1))
        painter.drawPath(path)

    def selected_rooms(self):
        return tuple(room_id for room_id, check in self.checks.items() if check.isChecked())
