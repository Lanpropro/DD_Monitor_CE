"""Review a local schedule image before adding its recording times."""
from datetime import date, timedelta
import json

from PySide6.QtCore import QDate, QProcess, QRectF, Qt, QTime, QTimer
from PySide6.QtGui import QImageReader, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractSpinBox, QCheckBox, QDateEdit, QDialog, QFrame, QHBoxLayout, QLabel,
    QLayout, QScrollArea, QTimeEdit, QVBoxLayout, QWidget,
)

from . import theme
from .corner_geometry import continuous_path
from .recording_calendar import CalendarEntry, extract_calendar, next_monday
from .settings_window import SettingsTitleBar
from .ui import ActionButton, HintLabel, SelectControl, page_header
from .windows_calendar_ocr import calendar_ocr_command


class RecordingCalendarDialog(QDialog):
    def __init__(self, parent, path, *, today=None):
        super().__init__(parent, Qt.Dialog | Qt.FramelessWindowHint)
        self.setWindowTitle('识别直播日历')
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setProperty('customControlSurface', True)
        theme.signals().changed.connect(self.update)
        self.today = today or date.today()
        self.rows = []
        screen = self.screen().availableGeometry()
        self.resize(min(900, screen.width() - 32), min(610, screen.height() - 32))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 16, 20, 16)
        bar = SettingsTitleBar(self)
        bar.row.setContentsMargins(0, 0, 0, 0)
        bar.breadcrumb.hide()
        bar.row.takeAt(1)
        bar.row.insertLayout(0, page_header(self.windowTitle(), '对照原图核对日期和时间，勾选要加入计划的场次。'), 1)
        bar.close_button.setAccessibleName('关闭日历导入')
        outer.addWidget(bar)

        options = QHBoxLayout()
        options.addWidget(QLabel('录制频率'))
        self.frequency = SelectControl()
        self.frequency.setAccessibleName('录制频率')
        self.frequency.addItems(('仅此一周', '每周重复'))
        self.frequency.currentIndexChanged.connect(self._validate)
        options.addWidget(self.frequency)
        options.addSpacing(12)
        options.addWidget(QLabel('参考周一'))
        self.week = QDateEdit(QDate(next_monday(self.today)))
        self.week.setDisplayFormat('yyyy/MM/dd')
        self.week.setCalendarPopup(True)
        self.week.setFixedHeight(theme.CONTROL_HEIGHT)
        self.week.setMinimumWidth(self.week.fontMetrics().horizontalAdvance('2026/11/30') + 62)
        self.week.setAccessibleName('日期未识别时使用的参考周一')
        self.week.setToolTip('只有星期、未识别到完整日期的场次，按这周换算。')
        self.week.dateChanged.connect(self._move_week)
        options.addWidget(self.week)
        options.addStretch()
        outer.addLayout(options)

        body = QHBoxLayout()
        preview = QLabel(alignment=Qt.AlignCenter)
        preview.setAccessibleName('直播日历原图')
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isValid():
            size.scale(max(140, self.width() // 3), max(160, self.height() - 170), Qt.KeepAspectRatio)
            reader.setScaledSize(size)
        image = reader.read()
        if image.isNull():
            preview.setText('无法预览图片')
        else:
            preview.setPixmap(QPixmap.fromImage(image))
        body.addWidget(preview)
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        content = QWidget()
        content.setAutoFillBackground(False)
        self.list = QVBoxLayout(content)
        self.list.setContentsMargins(0, 0, 6, 0)
        self.list.setSizeConstraint(QLayout.SetMinimumSize)
        self.list.addStretch()
        scroll.setWidget(content)
        body.addWidget(scroll, 1)
        outer.addLayout(body, 1)

        self.hint = HintLabel('正在使用本机 Windows OCR 识别日历…')
        outer.addWidget(self.hint)
        self.warning = HintLabel('选中的单周场次日期已过，或开始与结束时间相同。')
        self.warning.hide()
        outer.addWidget(self.warning)
        actions = QHBoxLayout()
        add = ActionButton('补录一场', self)
        add.setAutoDefault(False)
        add.clicked.connect(lambda: self._add_row(CalendarEntry(None, 20 * 60, None, '', True)))
        actions.addWidget(add)
        actions.addStretch()
        cancel = ActionButton('取消', self)
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        self.confirm = ActionButton('加入已选场次', self)
        self.confirm.setObjectName('PrimaryButton')
        self.confirm.setDefault(True)
        self.confirm.clicked.connect(self.accept)
        actions.addWidget(self.confirm)
        outer.addLayout(actions)
        self._validate()

        self.process = QProcess(self)
        self.timeout = QTimer(self, singleShot=True, interval=20000)
        self.timeout.timeout.connect(self.process.kill)
        self.process.finished.connect(self._recognized)
        self.process.errorOccurred.connect(self._ocr_error)
        self.finished.connect(self._cancel_ocr)
        program, arguments, environment = calendar_ocr_command(path)
        self.process.setProcessEnvironment(environment)
        self.process.start(program, arguments)
        self.timeout.start()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        path = continuous_path(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 22)
        painter.fillPath(path, theme.qcolor(theme.BG))
        painter.setPen(QPen(theme.qcolor(theme.BORDER_STRONG), 1))
        painter.drawPath(path)

    def _add_row(self, entry):
        card = QFrame(objectName='PluginCard')
        layout = QVBoxLayout(card)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)
        line = QHBoxLayout()
        selected = QCheckBox()
        selected.setAccessibleName('选中场次')
        selected.setToolTip('加入这场直播到录制计划')
        line.addWidget(selected)
        when = QDateEdit(QDate(entry.day) if isinstance(entry.day, date) else self.week.date().addDays(entry.day or 0))
        when.setCalendarPopup(True)
        when.setDisplayFormat('MM/dd ddd')
        when.setAccessibleName('直播日期')
        when.setFixedHeight(theme.CONTROL_HEIGHT)
        when.setMinimumWidth(when.fontMetrics().horizontalAdvance('12/31 周三') + 46)
        line.addWidget(when)
        start = QTimeEdit(QTime(*divmod(entry.start, 60)))
        end = QTimeEdit(QTime(*divmod(entry.start if entry.end is None else entry.end, 60)))
        for field, name in ((start, '开播时间'), (end, '结束时间')):
            field.setDisplayFormat('HH:mm')
            field.setAccessibleName(name)
            field.setFixedHeight(theme.CONTROL_HEIGHT)
            field.setButtonSymbols(QAbstractSpinBox.NoButtons)
            field.setFixedWidth(field.fontMetrics().horizontalAdvance('00:00') + 46)
            line.addWidget(field)
        until_offline = QCheckBox('至下播')
        until_offline.setChecked(entry.end is None)
        end.setVisible(entry.end is not None)
        until_offline.toggled.connect(end.setHidden)
        line.addWidget(until_offline)
        line.addStretch()
        layout.addLayout(line)
        note = HintLabel('')
        note.setMinimumHeight(note.fontMetrics().height())
        layout.addWidget(note)
        row = (selected, when, start, end, until_offline, note, entry)
        when.dateChanged.connect(lambda: when.setProperty('manualDate', True))
        for signal in (selected.toggled, when.dateChanged, start.timeChanged, end.timeChanged, until_offline.toggled):
            signal.connect(self._validate)
        self.rows.append(row)
        self.list.insertWidget(self.list.count() - 1, card)
        self._validate()

    def _move_week(self, value):
        monday = value.addDays(1 - value.dayOfWeek())
        if monday != value:
            self.week.setDate(monday)
            return
        for _, when, _, _, _, _, entry in self.rows:
            if not isinstance(entry.day, date) and not when.property('manualDate'):
                when.setDate(monday.addDays(entry.day or 0))
                when.setProperty('manualDate', False)
        self._validate()

    def _validate(self):
        repeat = bool(self.frequency.currentIndex())
        count, valid = 0, True
        for selected, when, start, end, until_offline, note, entry in self.rows:
            past = not repeat and when.date().toPython() < self.today
            next_day = not until_offline.isChecked() and end.time() < start.time()
            needs_date = entry.day is None and not when.property('manualDate')
            message = ('请核对日期' if needs_date else '请核对这一场' if entry.review else '')
            labels = (message, '日期已过' if past else '', '结束时间为次日' if next_day else '', entry.text)
            note.setText(' · '.join(filter(None, labels)))
            note.setVisible(bool(note.text()))
            count += selected.isChecked()
            if selected.isChecked() and (past or (not until_offline.isChecked() and start.time() == end.time())):
                valid = False
        self.warning.setVisible(not valid)
        self.confirm.setEnabled(bool(count) and valid)

    def schedule(self):
        repeat = bool(self.frequency.currentIndex())
        return tuple((when.date().dayOfWeek() - 1 if repeat else when.date().toPython().isoformat(),
                      start.time().hour() * 60 + start.time().minute(),
                      None if until_offline.isChecked() else end.time().hour() * 60 + end.time().minute())
                     for selected, when, start, end, until_offline, _, _ in self.rows if selected.isChecked())

    def _ocr_error(self, error):
        if error == QProcess.FailedToStart:
            self.timeout.stop()
            self.hint.setText('无法启动 Windows OCR，可以手动补录。')

    def _recognized(self, code, _status):
        self.timeout.stop()
        if not self.isVisible():
            return
        try:
            result = json.loads(bytes(self.process.readAllStandardOutput())) if code == 0 else {}
        except (UnicodeError, ValueError):
            result = {}
        if result.get('error') == 'language':
            result_hint = '当前 Windows 没有可用的 OCR 语言包，可以手动补录。'
        elif 'passes' not in result:
            result_hint = '无法识别此图片，可以更换图片或手动补录。'
        else:
            entries = extract_calendar(result['passes'], self.week.date().toPython())
            for entry in entries:
                self._add_row(entry)
            result_hint = (f'识别到 {len(entries)} 场候选。仅有开始时间的场次会录至下播。' if entries
                           else '未读出明确的直播时间，可以对照原图补录。')
            if any(type(entry.day) is int for entry in entries):
                result_hint += ' 日期未识别的场次请核对参考周。'
        self.hint.setText(result_hint)

    def _cancel_ocr(self):
        self.timeout.stop()
        if self.process.state() != QProcess.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)
