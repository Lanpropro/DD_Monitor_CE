"""Independent, non-modal reader for official announcements."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QToolButton

from .announcement_content import set_announcement_content
from .announcement_style import style_announcement_button
from .notice_dialog import NoticeDialog


class AnnouncementWindow(NoticeDialog):
    def __init__(self, host, announcement, progress):
        key, title, body, url, markdown = announcement
        # A transient dialog would stay above the wall even when the wall has focus.
        super().__init__("官方公告", title, "我知道了", settings=host.settings, link=url)
        self.key = key
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint | Qt.WindowMinimizeButtonHint)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle(title)
        self.setWindowIcon(host.windowIcon())
        self.setMinimumSize(380, 300)
        area = host.screen().availableGeometry()
        self.resize(min(self.DEFAULT_WIDTH, area.width() - 24), min(self.DEFAULT_HEIGHT, area.height() - 24))
        self.move(area.center() - self.rect().center())
        self.minimize_button = QToolButton(self.window_header)
        self.minimize_button.setFixedSize(34, 34)
        self.minimize_button.setText("−")
        self.minimize_button.setAccessibleName("最小化")
        self.minimize_button.setToolTip("最小化")
        self.minimize_button.setCursor(Qt.PointingHandCursor)
        self.minimize_button.setStyleSheet(
            "QToolButton {font-size: 20px; border: 1px solid palette(mid); border-radius: 17px; background: palette(base);}"
            "QToolButton:hover {background: palette(button);} QToolButton:pressed {background: palette(highlight);}")
        self.minimize_button.clicked.connect(self.showMinimized)
        row = self.window_header.row
        row.insertWidget(row.indexOf(self.window_header.close_button), self.minimize_button)
        style_announcement_button(self.confirm_button, key, closing=True)
        set_announcement_content(self.content, body, url, markdown)
        self._progress = progress
        if progress:
            bar = self.content.verticalScrollBar()
            bar.rangeChanged.connect(self._restore_progress)
            bar.actionTriggered.connect(self._stop_restoring)
            QTimer.singleShot(0, self, self._restore_progress)

    def _restore_progress(self):
        # Both the first layout and late Markdown images change the scroll range.
        bar = self.content.verticalScrollBar()
        if self._progress:
            bar.setValue(round(self._progress * bar.maximum()))

    def _stop_restoring(self):
        self._progress = 0
        bar = self.content.verticalScrollBar()
        bar.rangeChanged.disconnect(self._restore_progress)
        bar.actionTriggered.disconnect(self._stop_restoring)

    def reading_progress(self):
        bar = self.content.verticalScrollBar()
        if not bar.maximum() or (self._progress and not bar.value()):
            return self._progress
        if 0 < bar.value() < bar.maximum():
            return bar.value() / bar.maximum()
        return 0
