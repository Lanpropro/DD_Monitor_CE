"""Isolated recording schedule fields with a gallery-only date picker."""
import re

from PySide6.QtCore import QDate, QEvent, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QAbstractButton, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QVBoxLayout, QWidget)

from ddm import theme
from ddm.recording_schedule_dialog import RecordingScheduleDialog
from .bewly_inputs import BLUE, fill, ink, muted


class CalendarPanel(QWidget):
    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setBrush(QColor('#ffffff' if theme.is_light() else '#303239'))
            p.setPen(QPen(fill(2), 1))
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 12, 12)
            p.drawLine(12, self.height()-49, self.width()-12, self.height()-49)


class DayButton(QAbstractButton):
    def __init__(self, text=''):
        super().__init__()
        self.setText(text)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_Hover)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Enter, Qt.Key_Return):
            self.click()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        state = self.property('dayState')
        color = muted() if state == 'other' else BLUE if state == 'today' else ink()
        bg = fill(2 if self.isDown() else 1) if self.underMouse() else QColor(Qt.transparent)
        if not self.isEnabled():
            bg, color = QColor(Qt.transparent), '#878991'
        if state == 'chosen':
            bg, color = QColor(BLUE), '#ffffff'
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            if not self.isEnabled():
                p.setOpacity(.45)
            p.setPen(QPen(QColor(BLUE), 1) if self.hasFocus() else Qt.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 8, 8)
            p.setPen(QColor(color))
            font = self.font()
            font.setPixelSize(13)
            p.setFont(font)
            if self.text() == '日历':
                p.setPen(QPen(QColor(ink()), 1.5))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(7, 8, 14, 13, 2, 2)
                p.drawLine(7, 12, 21, 12)
                for x in (11, 17):
                    p.drawLine(x, 6, x, 10)
            else:
                p.drawText(self.rect(), Qt.AlignCenter, self.text())


class Picker(QWidget):
    def __init__(self, field):
        super().__init__()
        self.field = field
        self.page = field.date()
        self.empty = False
        self.setFixedSize(288, 402)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.edit = QLineEdit(self.page.toString('yyyy-MM-dd'))
        self.edit.setPlaceholderText('选择日期')
        self.edit.setObjectName('bewlyDate')
        self.edit.setAccessibleName('日期')
        self.edit.setFixedSize(115, 28)
        row.addWidget(self.edit)
        self.open = DayButton('日历')
        self.open.setFixedSize(28, 28)
        self.open.setAccessibleName('日历')
        self.open.setParent(self.edit)
        self.open.move(86, 0)
        self.open.clicked.connect(self.toggle)
        row.addStretch()
        self.panel = CalendarPanel()
        self.panel.setFixedSize(280, 358)
        layout.addWidget(self.panel)
        layout.addStretch()
        self.panel.hide()
        body = QVBoxLayout(self.panel)
        body.setContentsMargins(10, 8, 10, 8)
        head = QHBoxLayout()
        head.setSpacing(2)
        body.addLayout(head)
        self.year, self.month = QLabel(), QLabel()
        for label in (self.year, self.month):
            label.setAlignment(Qt.AlignCenter)
        for text, delta, name in [('‹', -12, '上一年'), ('›', 12, '下一年'),
                                  ('⌃', -1, '上个月'), ('⌄', 1, '下个月')]:
            if delta == -1:
                head.addSpacing(18)
            if delta > 0:
                head.addWidget(self.year if delta == 12 else self.month, 1)
            button = DayButton(text)
            button.setAccessibleName(name)
            button.setFixedSize(26, 28)
            button.clicked.connect(lambda _, step=delta: self.move_month(step))
            head.addWidget(button)
        grid = QGridLayout()
        grid.setSpacing(3)
        body.addLayout(grid)
        for i, name in enumerate('日一二三四五六'):
            grid.addWidget(QLabel(name, alignment=Qt.AlignCenter), 0, i)
        self.days = []
        for i in range(42):
            button = DayButton()
            button.setFixedSize(32, 32)
            button.clicked.connect(lambda _, b=button: self.choose(b.day))
            self.days.append(button)
            grid.addWidget(button, 1+i//7, i%7)
        body.addSpacing(9)
        footer = QHBoxLayout()
        body.addLayout(footer)
        self.clear = DayButton('清除')
        self.today = DayButton('今天')
        self.today.setProperty('dayState', 'today')
        for button in (self.clear, self.today):
            button.setFixedSize(56, 28)
        self.clear.clicked.connect(lambda: self.choose(QDate()))
        self.today.clicked.connect(lambda: self.choose(QDate.currentDate()))
        footer.addWidget(self.clear)
        footer.addStretch()
        footer.addWidget(self.today)
        for button in self.findChildren(DayButton):
            button.setCursor(Qt.PointingHandCursor)
            button.setProperty('customControlSurface', True)
        self.edit.returnPressed.connect(self.commit)
        self.edit.editingFinished.connect(self.finish_edit)
        QApplication.instance().installEventFilter(self)

    def eventFilter(self, target, event):
        if not self.isVisible():
            return False
        if event.type() == QEvent.MouseButtonPress:
            if target is self.edit:
                self.show_page()
            elif self.panel.isVisible() and isinstance(target, QWidget) and not self.isAncestorOf(target):
                self.panel.hide()
        if event.type() == QEvent.KeyPress and event.key() == Qt.Key_Escape:
            if target is self.edit or self.panel.isVisible():
                self.restore()
                self.panel.hide()
                return True
        return False

    def toggle(self):
        if self.panel.isVisible():
            self.panel.hide()
        else:
            self.show_page()

    def show_page(self):
        self.page = QDate.currentDate() if self.empty else self.field.date()
        self.move_month(0)
        self.panel.show()

    def move_month(self, step):
        first = QDate(self.page.year(), self.page.month(), 1).addMonths(step)
        if first.year() < 1752 or first.year() > 9999:
            return
        self.page = first
        self.year.setText(f'{first.year()} 年')
        self.month.setText(f'{first.month()} 月')
        for i, b in enumerate(self.days):
            b.day = first.addDays(i-first.dayOfWeek()%7)
            b.setText(str(b.day.day()))
            b.setAccessibleName(b.day.toString(Qt.ISODate))
            b.setEnabled(self.field.minimumDate() <= b.day <= self.field.maximumDate())
            state = 'other' if b.day.month() != first.month() else 'normal'
            if b.day == QDate.currentDate():
                state = 'today'
            if not self.empty and b.day == self.field.date():
                state = 'chosen'
            b.setProperty('dayState', state)
            b.update()

    def restore(self):
        self.edit.setText('' if self.empty else self.field.date().toString(Qt.ISODate))

    def finish_edit(self):
        if self.edit.isModified():
            self.commit()

    def commit(self):
        raw = self.edit.text().strip()
        if not raw:
            self.choose(QDate())
            return
        match = re.fullmatch(r'(\d{4})-(\d{1,2})-(\d{1,2})', raw.replace('/', '-').replace(
            '年', '-').replace('月', '-').removesuffix('日'))
        day = QDate(*map(int, match.groups())) if match else QDate()
        if day.isValid() and self.field.minimumDate() <= day <= self.field.maximumDate():
            self.choose(day)
        else:
            self.restore()

    def choose(self, day):
        self.empty = not day.isValid()
        if not self.empty:
            self.field.setDate(day)
        self.restore()
        self.panel.hide()


def build(key):
    owner = RecordingScheduleDialog(None, [(QDate.currentDate().toString(Qt.ISODate), 420, 1140)])
    _, date, start, end, _ = owner.rows[0]
    if key == 'bw-date':
        date.setMaximumDate(QDate.currentDate())
        sample = Picker(date)
        sample.setProperty('gallerySize', sample.size())
    else:
        sample = QWidget()
        row = QHBoxLayout(sample)
        row.setSpacing(8)
        for field in (start, end):
            field.setFixedSize(112, 34)
            if field is end:
                row.addWidget(QLabel('–'))
            row.addWidget(field)
    sample._gallery_owner = owner
    sample.setStyleSheet(f"""
        QLineEdit#bewlyDate {{color:{ink()};background:#22838391;border:1px solid transparent;
            padding:0 24px 0 8px;border-radius:8px;font-size:13px;}}
        QLineEdit#bewlyDate:hover {{background:#40838391;}}
        QTimeEdit {{ background:#22838391;border:1px solid #50838391;
            color:{ink()};border-radius:8px;padding:0 12px;font-size:15px; }}
        QTimeEdit:focus,QLineEdit#bewlyDate:focus {{border-color:{BLUE};}}
    """)
    return sample
