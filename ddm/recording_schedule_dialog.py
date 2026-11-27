"""Recording conditions for a streamer or a merged monitoring card."""
from PySide6.QtCore import QTime
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
    QTimeEdit, QVBoxLayout, QWidget,
)

from .recording_schedule import WEEKDAYS, normalize_schedule, normalize_title_keywords
from .ui import SelectControl


class RecordingScheduleDialog(QDialog):
    def __init__(self, parent, schedule, keywords=()):
        super().__init__(parent)
        self.setWindowTitle('编辑录制计划')
        self.resize(520, 420)
        self.rows = []
        outer = QVBoxLayout(self)
        description = QLabel('时段和关键词可只填一项。都填写时，直播须在时段内且标题包含任一关键词才开录。')
        description.setWordWrap(True)
        outer.addWidget(description)
        keyword_label = QLabel('直播间标题关键词')
        self.keyword_input = QLineEdit('、'.join(keywords))
        self.keyword_input.setPlaceholderText('多个关键词用逗号或顿号分隔')
        keyword_label.setBuddy(self.keyword_input)
        outer.addWidget(keyword_label)
        outer.addWidget(self.keyword_input)
        timing = QLabel('每周录制时段（电脑本地时间，结束早于开始时跨至次日）')
        timing.setWordWrap(True)
        outer.addWidget(timing)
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

    def title_keywords(self):
        return normalize_title_keywords(self.keyword_input.text())
