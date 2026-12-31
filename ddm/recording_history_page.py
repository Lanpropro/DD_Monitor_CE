"""Recording history and recovery inside the recording settings page."""
from pathlib import Path

from PySide6.QtCore import QDateTime, QSignalBlocker, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPainter, QTextOption
from PySide6.QtWidgets import (
    QHBoxLayout, QListWidget, QListWidgetItem, QPlainTextEdit, QSizePolicy,
    QStyle, QStyledItemDelegate, QVBoxLayout, QWidget,
)

from . import theme
from .notification_center import reveal_file
from .streamer_monitor_panel import monitor_elapsed
from .ui import ActionButton, HintLabel, SettingsSurface, TitleLabel


_STATUS = {'recording': '录制中', 'exporting': '导出中', 'saved': '已保存',
           'failed': '失败', 'interrupted': '已中断', 'retrying': '重新导出中'}


class _HistoryRow(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(1, option.fontMetrics.height() * 2 + 20)

    def paint(self, painter, option, index):
        name, state, started, duration = index.data(Qt.UserRole)
        status = _STATUS[state]
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setFont(option.font)
        rect = option.rect.adjusted(1, 1, -1, -1)
        selected = option.state & QStyle.State_Selected
        if selected or option.state & QStyle.State_MouseOver:
            painter.setBrush(theme.qcolor(theme.ACCENT_SOFT if selected else theme.CONTENT_HOVER))
            painter.setPen(theme.qcolor(theme.ACCENT) if selected else Qt.NoPen)
            painter.drawRoundedRect(rect, theme.RADIUS_MD, theme.RADIUS_MD)
        metrics = option.fontMetrics
        line = rect.adjusted(12, 0, -12, 0)
        line.setHeight(rect.height() // 2)
        line.translate(0, 3)
        painter.setPen(theme.qcolor(theme.TEXT1))
        painter.drawText(line, Qt.AlignVCenter | Qt.AlignRight, status)
        dot = line.right() - metrics.horizontalAdvance(status) - 10
        painter.setPen(Qt.NoPen)
        painter.setBrush(theme.qcolor({'saved': theme.SUCCESS, 'failed': theme.ERROR,
                                       'interrupted': theme.WARNING}.get(state, theme.ACCENT)))
        painter.drawEllipse(dot - 4, line.center().y() - 3, 8, 8)
        painter.setPen(theme.qcolor(theme.TEXT1))
        painter.drawText(line, Qt.AlignVCenter, metrics.elidedText(name, Qt.ElideRight, dot - line.left() - 14))
        line.translate(0, line.height() - 6)
        painter.setPen(theme.qcolor(theme.TEXT2))
        painter.drawText(line, Qt.AlignVCenter | Qt.AlignRight, duration)
        space = line.width() - metrics.horizontalAdvance(duration) - 8
        painter.drawText(line, Qt.AlignVCenter, metrics.elidedText(started, Qt.ElideRight, space))
        painter.restore()


class RecordingHistoryPage(QWidget):
    backRequested = Signal()

    def __init__(self, parent, recorder):
        super().__init__(parent)
        self.recorder = recorder
        self._entries = []
        self.setAccessibleName('录制历史')
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 6, 0)
        body.setSpacing(14)
        header = QHBoxLayout()
        header.addWidget(TitleLabel('录制历史', self))
        header.addStretch()
        self.back_button = ActionButton('‹ 返回录制设置', self)
        self.back_button.setAutoDefault(False)
        self.back_button.setAccessibleName('返回录制设置')
        self.back_button.clicked.connect(self.backRequested)
        header.addWidget(self.back_button)
        body.addLayout(header)
        self.warning = HintLabel()
        self.warning.setTextFormat(Qt.PlainText)
        self.warning.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        body.addWidget(self.warning)
        card = SettingsSurface(self)
        content = QVBoxLayout(card)
        content.setContentsMargins(6, 6, 6, 6)
        self.empty = HintLabel('暂无录制历史')
        self.empty.setAlignment(Qt.AlignCenter)
        content.addWidget(self.empty)
        self.list = QListWidget(card)
        self.list.setAccessibleName('最近的录制')
        self.list.setStyleSheet('QListWidget { background: transparent; border: none; outline: none; }')
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setUniformItemSizes(True)
        self.list.setMouseTracking(True)
        self.list.setItemDelegate(_HistoryRow(self.list))
        self.list.currentRowChanged.connect(self._show_entry)
        content.addWidget(self.list)
        body.addWidget(card, 3)

        self.details = QPlainTextEdit(self)
        self.details.setAccessibleName('录制详情')
        self.details.setReadOnly(True)
        self.details.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.details.setTabChangesFocus(True)
        body.addWidget(self.details, 1)
        actions = QHBoxLayout()
        actions.addStretch()
        self.locate = ActionButton(parent=self)
        self.locate.setAutoDefault(False)
        self.locate.clicked.connect(self._locate)
        actions.addWidget(self.locate)
        self.retry = ActionButton(parent=self)
        self.retry.setObjectName('PrimaryButton')
        self.retry.setAutoDefault(False)
        self.retry.clicked.connect(self._retry)
        actions.addWidget(self.retry)
        body.addLayout(actions)

        self.timer = QTimer(self, interval=2000)
        self.timer.timeout.connect(self.refresh)

    def showEvent(self, event):
        self.refresh()
        self.timer.start()
        super().showEvent(event)

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def select_record(self, record_id):
        self.refresh()
        for index, entry in enumerate(self._entries):
            if entry['id'] == record_id:
                self.list.setCurrentRow(index)
                self.list.scrollToItem(self.list.item(index))
                break

    def _current(self):
        index = self.list.currentRow()
        return self._entries[index] if index >= 0 else {}

    def refresh(self):
        history = self.recorder.history
        entries = history.entries()
        warning = getattr(history, 'warning', '')
        self.warning.setText(warning)
        self.warning.setVisible(bool(warning))
        if entries and entries == self._entries:
            return
        current = self._current()
        selected = 0
        scroll = self.list.verticalScrollBar()
        position = scroll.value()
        with QSignalBlocker(self.list):
            for i, entry in enumerate(entries):
                if entry['id'] == current.get('id'):
                    selected = i
                if i < len(self._entries) and entry == self._entries[i]:
                    continue
                name = entry['name'] or entry['room_id']
                if entry['title']:
                    name += '  ·  ' + entry['title']
                started = QDateTime.fromSecsSinceEpoch(int(entry['started_at'])).toString('yyyy-MM-dd HH:mm:ss')
                name = ' '.join(name.split())
                state = entry['status']
                duration = monitor_elapsed(0, entry['duration'])
                if not entry['duration'] and state in ('interrupted', 'retrying'):
                    duration = '时长待确认'
                item = self.list.item(i) if i < self.list.count() else QListWidgetItem(self.list)
                item.setText(' '.join((name, _STATUS[state], started, duration)))
                item.setData(Qt.UserRole, (name, state, started, duration))
            while self.list.count() > len(entries):
                self.list.takeItem(self.list.count() - 1)
            self._entries = entries
            self.list.setCurrentRow(selected if entries else -1)
            scroll.setValue(position)
        self.list.setVisible(bool(entries))
        self.empty.setVisible(not entries)
        if not entries or self._current() != current:
            self._show_entry()

    def _show_entry(self):
        entry = self._current()
        self.details.setVisible(bool(entry))
        if not entry:
            self.locate.hide()
            self.retry.hide()
            return
        saved = entry['status'] == 'saved' and entry['path']
        lines = [f"{entry['name']}  ·  房间 {entry['room_id']}", entry['title']]
        if entry['error']:
            lines.append(('说明  ' if saved else '原因  ') + entry['error'])
        if entry['path']:
            lines.append(('文件  ' if saved else '目标  ') + entry['path'])
        if not saved and entry['folder']:
            lines.append('分段  ' + str(Path(entry['folder']) / '.ddm-parts'))
        text = '\n'.join(filter(None, lines))
        if text != self.details.toPlainText():
            self.details.setPlainText(text)
        self.locate.setText('定位文件' if saved else '打开分段目录')
        self.locate.setVisible(bool(saved or entry['folder']))
        self.retry.setText('尝试恢复' if entry['status'] == 'interrupted' else '重新导出')
        retryable = entry['retryable'] and entry['status'] in ('failed', 'interrupted')
        self.retry.setVisible(retryable)
        self.retry.setEnabled(retryable)

    def _locate(self):
        entry = self._current()
        if entry['status'] == 'saved' and entry['path']:
            path = Path(entry['path'])
            if path.is_file():
                reveal_file(path)
                return
        else:
            folder = Path(entry['folder']) / '.ddm-parts'
            if folder.is_dir() and QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
                return
        self._error('无法定位，请检查文件是否已移动或删除。')

    def _error(self, message):
        self._show_entry()
        self.details.setPlainText(message + '\n' + self.details.toPlainText())

    def _retry(self):
        self.retry.setEnabled(False)
        message = self.recorder.retry_recording(self._current()['id'])
        self.refresh()
        if message:
            self._error(message)
