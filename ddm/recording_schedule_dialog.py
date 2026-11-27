"""Shared editor for room and follow-folder recording schedules."""
from PySide6.QtCore import QTime
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QTimeEdit, QVBoxLayout, QWidget,
)

from .recording_schedule import WEEKDAYS, normalize_schedule
from .ui import SelectControl


class RecordingScheduleDialog(QDialog):
    def __init__(self, parent, schedule, *, hint=''):
        super().__init__(parent)
        self.setWindowTitle('编辑录制计划')
        self.resize(500, 350)
        self.rows = []
        outer = QVBoxLayout(self)
        description = QLabel('每周重复，按电脑本地时间执行。结束早于开始时，录制至次日。')
        description.setWordWrap(True)
        outer.addWidget(description)
        if hint:
            scope = QLabel(hint)
            scope.setWordWrap(True)
            outer.addWidget(scope)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        body = QWidget(scroll)
        self.row_layout = QVBoxLayout(body)
        self.row_layout.addStretch()
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        add = QPushButton('添加时段')
        add.clicked.connect(lambda: self.add_row())
        outer.addWidget(add)
        self.error = QLabel('开始与结束时间相同，请修改或删除该时段。')
        self.error.setWordWrap(True)
        outer.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.save = buttons.button(QDialogButtonBox.Save)
        self.save.setText('保存')
        buttons.button(QDialogButtonBox.Cancel).setText('取消')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        for row in schedule:
            self.add_row(*row)
        self._validate()

    def add_row(self, day=0, start=20 * 60, end=22 * 60):
        row = QWidget(self)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        weekday = SelectControl()
        weekday.setAccessibleName('星期')
        weekday.addItems(WEEKDAYS)
        weekday.setCurrentIndex(day)
        opening, closing = (QTimeEdit(QTime(*divmod(value, 60))) for value in (start, end))
        for field, label in ((opening, '开始时间'), (closing, '结束时间')):
            field.setDisplayFormat('HH:mm')
            field.setAccessibleName(label)
            field.timeChanged.connect(self._validate)
        next_day = QLabel('次日')
        remove = QPushButton('删除')
        item = (row, weekday, opening, closing, next_day)
        remove.clicked.connect(lambda: self._remove(item))
        for widget in (weekday, opening, closing, next_day, remove):
            layout.addWidget(widget)
        self.rows.append(item)
        self.row_layout.insertWidget(self.row_layout.count() - 1, row)
        self._validate()

    def _remove(self, item):
        self.rows.remove(item)
        self.row_layout.removeWidget(item[0])
        item[0].hide()
        item[0].deleteLater()
        self._validate()

    def _validate(self):
        valid = True
        for _, _, opening, closing, next_day in self.rows:
            next_day.setEnabled(closing.time() < opening.time())
            valid = valid and opening.time() != closing.time()
        self.error.setVisible(not valid)
        self.save.setEnabled(valid)

    def schedule(self):
        def minutes(field):
            return field.time().hour() * 60 + field.time().minute()

        return normalize_schedule([(weekday.currentIndex(), minutes(opening), minutes(closing))
                                   for _, weekday, opening, closing, _ in self.rows])
