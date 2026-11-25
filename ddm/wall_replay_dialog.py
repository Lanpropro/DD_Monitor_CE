"""Choose which wall rooms retain rolling replay caches."""

from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QScrollArea,
                               QSpinBox, QVBoxLayout, QWidget)

from .ui import ActionButton, StepperControl, page_header


class ReplaySelection(QDialog):
    def __init__(self, parent, rooms, selected, minutes):
        super().__init__(parent)
        self.setWindowTitle('直播回放')
        self.resize(420, 360)
        outer = QVBoxLayout(self)
        outer.addLayout(page_header('直播回放', '勾选要缓存的直播，确认后开始。每路使用自己的回放时间轴。'))
        scroll = QScrollArea(self, widgetResizable=True)
        items = QWidget(scroll)
        layout = QVBoxLayout(items)
        self.checks = {}
        for room_id, name in rooms.items():
            check = QCheckBox(str(name).replace('&', '&&'), items)
            check.setChecked(room_id in selected)
            check.setToolTip(f'房间号 {room_id}')
            layout.addWidget(check)
            self.checks[room_id] = check
        if not rooms:
            layout.addWidget(QLabel('当前画面墙没有开播的直播间'))
        layout.addStretch(1)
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
        confirm.setDefault(True)
        cancel.clicked.connect(self.reject)
        confirm.clicked.connect(self.accept)
        controls.addWidget(cancel)
        controls.addWidget(confirm)
        outer.addLayout(controls)

    def selected_rooms(self):
        return tuple(room_id for room_id, check in self.checks.items() if check.isChecked())
