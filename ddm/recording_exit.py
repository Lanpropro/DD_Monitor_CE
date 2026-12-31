"""Confirmation and responsive progress while the main window saves recordings."""
import time

from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QScrollArea, QSystemTrayIcon, QTextEdit, QVBoxLayout, QWidget

from . import images, theme
from .ui import AnimatedDialog, AnimatedMenu, Avatar, ElidedLabel, HintLabel, SettingsProgressBar, TitleLabel
from .ui.text_button import TextButton, install_text_action
from .window_chrome import install_window_chrome


def tracked(session):
    return session.recording or session.save_cache_on_stop or getattr(session, 'save_on_seal', False)


def pending_tasks(window):
    recorder = window.recorder
    for session in recorder.sessions.values():
        if tracked(session):
            session.save_task.full = session.recording
            yield session.save_task, '正在收尾' if session.stopping else '录制中'
    for task in recorder.export_tasks.values():
        yield task, '正在导出'
    for job in recorder.history.jobs.values():
        yield job.task, '正在导出'
    memory = window.wall_replay.memory
    for job in memory.exports:
        if job.is_alive():
            yield memory.exports[job], '正在导出'


def counts(window):
    active = stopping = 0
    for session in window.recorder.sessions.values():
        if tracked(session):
            if session.stopping:
                stopping += 1
            else:
                active += 1
    exports = (len(window.recorder.exports) + len(window.recorder.history.jobs)
               + sum(job.is_alive() for job in window.wall_replay.memory.exports))
    return active, stopping, exports


def duration(seconds):
    if seconds is None:
        return '估算中'
    minutes, seconds = divmod(seconds, 60)
    return f'约 {minutes} 分 {seconds} 秒' if minutes else f'约 {seconds} 秒'


class TaskList(QScrollArea):
    """Keep finished outputs visible during shutdown, including same-room exports."""
    def __init__(self, window, *, saving=False):
        super().__init__()
        self.saving = saving
        self.rows = {}
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setWidget(QWidget())
        self.box = QVBoxLayout(self.widget())
        self.box.setContentsMargins(0, 0, 8, 0)
        self.box.setAlignment(Qt.AlignTop)
        self.box.setSpacing(0)
        self.sync(window)

    def add_row(self, task):
        room = task.room
        room_id = str(room.get('room_id') or '')
        name = str(room.get('uname') or room_id or '未命名直播间')
        row = QWidget()
        box = QHBoxLayout(row)
        box.setContentsMargins(4, 5, 4, 5)
        box.setSpacing(10)
        avatar = Avatar(name, len(self.rows), size=32)
        if room_id:
            avatar.set_pixmap_image(images.load_room_avatar(room_id))
        box.addWidget(avatar)
        identity = QVBoxLayout()
        identity.setSpacing(0)
        kind = '直播录制' if task.full else '即时回放'
        detail = f"{kind}  ·  {room.get('display_room_id') or room_id}"
        for text in (name, detail):
            label = ElidedLabel()
            label.setTextFormat(Qt.PlainText)
            label.setText(text)
            label.setToolTip(text)
            if text == detail:
                label.setObjectName('AppSubtitle')
            identity.addWidget(label)
        box.addLayout(identity, 1)
        state = QLabel()
        state.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        eta = bar = None
        if self.saving:
            progress = QWidget()
            progress.setFixedWidth(190)
            column = QVBoxLayout(progress)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(5)
            labels = QHBoxLayout()
            labels.addWidget(state)
            eta = QLabel(objectName='AppSubtitle')
            eta.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            labels.addWidget(eta, 1)
            column.addLayout(labels)
            bar = SettingsProgressBar()
            bar.setAccessibleName(f'{name} {kind}导出进度')
            column.addWidget(bar)
            box.addWidget(progress)
        else:
            box.addWidget(state)
        row.setFixedHeight(52)
        self.box.addWidget(row)
        self.rows[task] = row, state, eta, bar

    def sync(self, window):
        live = dict(pending_tasks(window))
        if not self.saving:
            for task in self.rows.keys() - live.keys():
                row, *_ = self.rows.pop(task)
                self.box.removeWidget(row)
                row.deleteLater()
        for task in live:
            if task not in self.rows:
                self.add_row(task)
        self.setFixedHeight(52 * min(6, len(self.rows)))
        now = time.monotonic()
        # Keep unfinished tasks above saved items, even when the last exporter
        # would otherwise be below the fold. Preserve order within each group.
        order = sorted(self.rows, key=lambda task: (task.result is True, live.get(task) == '录制中'))
        for index, task in enumerate(order):
            row, state, eta, bar = self.rows[task]
            if self.box.itemAt(index).widget() is not row:
                self.box.insertWidget(index, row)
            if task.result is not None:
                text, color = ('已保存', theme.SUCCESS) if task.result else ('保存失败', theme.ERROR)
            else:
                text = live.get(task, '正在收尾')
                color = theme.ACCENT if text == '正在导出' else theme.TEXT2
            if self.saving:
                exporting = task.result is None and task.path is not None
                state.setAlignment((Qt.AlignLeft if exporting else Qt.AlignRight) | Qt.AlignVCenter)
                bar.setVisible(exporting)
                eta.setVisible(exporting)
                if exporting:
                    eta.setText(duration(task.remaining(now)))
                    bar.setValue(task.percent)
                    text = f'{text} {bar.value()}%'
            if state.text() != text:
                state.setText(text)
            style = f'color: {color}; font-weight: 600;'
            if state.styleSheet() != style:
                state.setStyleSheet(style)


def summary(tasks):
    return '录制中 {} 路      正在收尾 {} 路      正在导出 {} 项'.format(*tasks)


class RecordingExitDialog(AnimatedDialog):
    HIDE = 2

    def __init__(self, window, tasks):
        super().__init__(window)
        self.setWindowTitle('退出程序')
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)
        self.title = TitleLabel('仍有录制任务未完成')
        layout.addWidget(self.title)
        self.status = HintLabel(summary(tasks))
        layout.addWidget(self.status)
        self.tasks = TaskList(window)
        layout.addWidget(self.tasks)
        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.hint = HintLabel('将停止所有录制，保存完成后自动退出。')
        layout.addWidget(self.hint)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch()
        layout.addLayout(buttons)
        self.cancel = TextButton('取消', kind='text')
        self.cancel.clicked.connect(self.reject)
        self.tray = TextButton('隐藏到托盘', kind='text')
        self.tray.setVisible(window._tray.available())
        self.tray.clicked.connect(lambda: self.done(self.HIDE))
        self.save = TextButton('保存并退出', kind='primary')
        self.save.setDefault(True)
        self.save.clicked.connect(self.accept)
        for button in (self.cancel, self.tray, self.save):
            buttons.addWidget(button)
            install_text_action(button)

    def refresh(self):
        tasks = counts(self.parentWidget())
        self.status.setText(summary(tasks))
        self.tasks.sync(self.parentWidget())
        if any(tasks) != self.hint.isVisible():
            self.title.setText('仍有录制任务未完成' if any(tasks) else '当前没有待保存的任务')
            self.hint.setVisible(any(tasks))
            self.save.setText('保存并退出' if any(tasks) else '退出程序')
            self.adjustSize()


def handle_close(window, event):
    tray = window._tray
    if window._restart_requested or window._update_plan:
        return False
    if not tray.exit_requested and window.settings.get('close_behavior') == 'tray' and tray.available():
        return tray.handle_close(event)
    tasks = counts(window)
    if not any(tasks):
        return tray.handle_close(event)
    dialog = RecordingExitDialog(window, tasks)
    try:
        choice = dialog.exec()
    finally:
        dialog.deleteLater()
    if choice == QDialog.Accepted:
        return False
    tray.exit_requested = False
    event.ignore()
    if choice == RecordingExitDialog.HIDE:
        tray.hide()
    return True


class RecordingProgress(AnimatedDialog):
    def __init__(self, window):
        super().__init__(window)
        self.setWindowTitle('正在保存录像')
        self.setAttribute(Qt.WA_QuitOnClose, False)
        self.setModal(True)
        self.setMinimumWidth(520)
        install_window_chrome(self).close_button.hide()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)
        self.title = TitleLabel('保存完成后将自动退出')
        layout.addWidget(self.title)
        self.tasks = TaskList(window, saving=True)
        layout.addWidget(self.tasks)
        self.failures = []
        self.timer = QTimer(self)
        self.timer.setInterval(200)
        self.timer.timeout.connect(self.refresh)
        self.icon = window._tray.icon
        self.hide_button = TextButton('隐藏到托盘' if self.icon else '最小化', kind='text')
        install_text_action(self.hide_button)
        self.hide_button.clicked.connect(self.hide_progress)
        layout.addWidget(self.hide_button, 0, Qt.AlignRight)
        if self.icon:
            # 主窗口已收起原菜单，保存期间只开放进度入口。
            self.menu = AnimatedMenu(self)
            self.menu.addAction('查看保存进度', self.restore)
            self.icon.setContextMenu(self.menu)
            self.icon.setToolTip('正在保存录像，点击查看进度')
            self.icon.activated.connect(self.activate)
            self.icon.show()

    def activate(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.restore()

    def restore(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def hide_progress(self):
        if self.icon and self.icon.isVisible():
            self.hide()
        else:
            self.showMinimized()

    def reject(self):
        if self.timer.isActive():
            self.hide_progress()
        else:
            super().reject()

    def update_status(self):
        window = self.parentWidget()
        self.tasks.sync(window)
        return any(counts(window))

    def refresh(self):
        recorder = self.parentWidget().recorder
        recorder._poll()
        if self.update_status() or recorder.sessions:
            return
        self.timer.stop()
        if not self.failures:
            self.accept()
            return
        self.title.setText('部分录像未能保存')
        self.layout().insertWidget(1, HintLabel('请检查以下错误或原始分段目录。'))
        self.hide_button.hide()
        detail = QTextEdit()
        detail.setReadOnly(True)
        detail.setPlainText('\n'.join(self.failures))
        self.layout().addWidget(detail)
        done = TextButton('我知道了，退出', kind='primary')
        install_text_action(done)
        done.clicked.connect(self.accept)
        self.layout().addWidget(done, 0, Qt.AlignRight)
        self.restore()


def wait_for_recordings(window):
    if not any(counts(window)):
        return
    progress = RecordingProgress(window)
    recorder = window.recorder
    memory = window.wall_replay.memory
    connections = [sender.saveFailed.connect(progress.failures.append) for sender in (recorder, memory)]
    # QDialog.exec() 在隐藏时就返回。这里必须等到真正完成才能继续拆除播放器。
    loop = QEventLoop()
    progress.finished.connect(loop.quit)
    try:
        recorder.begin_shutdown()
        progress.update_status()
        progress.timer.start()
        progress.show()
        loop.exec()
    finally:
        if progress.icon:
            progress.icon.hide()
            progress.icon.activated.disconnect(progress.activate)
            progress.icon.setContextMenu(None)
        for connection in connections:
            progress.disconnect(connection)
        progress.deleteLater()
