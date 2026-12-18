"""Streamer monitoring popup anchored to the shared sidebar button."""
from PySide6.QtCore import QEvent, QPoint, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from .sidebar_navigation import NavigationButton
from .streamer_monitor_panel import StreamerMonitorPanel


class StreamerMonitorMenu(QFrame):
    settingsRequested = Signal()

    def __init__(self, button):
        super().__init__(button, Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.button = button
        self.read_rows = tuple
        self.setObjectName('StreamerMonitorMenu')
        self.setAccessibleName('主播监控')

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        header = QHBoxLayout()
        title = QLabel('主播监控', self)
        title.setObjectName('AppTitle')
        header.addWidget(title, 1)
        close = NavigationButton('关闭监控', 'close', self)
        close.setFixedSize(26, 26)
        close.clicked.connect(self._dismiss)
        header.addWidget(close)
        layout.addLayout(header)

        self.panel = StreamerMonitorPanel(self)
        self.panel.read_rows = lambda: self.read_rows()
        layout.addWidget(self.panel)
        self.settings_button = QPushButton('主播监控设置', self, objectName='IconButton')
        self.settings_button.clicked.connect(self._open_settings)
        self.actions = QHBoxLayout()
        self.actions.addWidget(self.settings_button)
        layout.addLayout(self.actions)

        button.setCheckable(True)
        button.clicked.connect(self._toggle)
        button.installEventFilter(self)

    def _toggle(self, checked):
        if not checked:
            self.hide()
            return
        self._refresh_actions()
        self.panel.refresh()
        button = self.button
        anchor = button.mapToGlobal(QPoint(0, button.height()))
        area = button.screen().availableGeometry().adjusted(8, 8, -8, -8)
        size = self.sizeHint()
        self.resize(min(size.width(), area.width()), min(360, size.height(), area.height()))
        if button.property('dockRail'):
            right = anchor.x() + button.width() + 7
            x = right if right + self.width() <= area.right() + 1 else anchor.x() - self.width() - 7
            y = anchor.y() - self.height()
        else:
            x = anchor.x() + button.width() - self.width()
            y = anchor.y() + 7
            if y + self.height() > area.bottom() + 1:
                y = anchor.y() - button.height() - self.height() - 7
        self.move(max(area.left(), min(x, area.right() + 1 - self.width())),
                  max(area.top(), min(y, area.bottom() + 1 - self.height())))
        from .panel_motion import show_panel
        show_panel(self, button, 'monitor')
        self.panel.scroll.setFocus(Qt.PopupFocusReason)

    def _refresh_actions(self):
        from .plugins import manager
        while self.actions.count() > 1:
            old = self.actions.takeAt(1).widget()
            old.hide()
            old.deleteLater()
        for context in tuple(getattr(manager(), '_contexts', ())):
            if context._active and context._monitor_action:
                label, _ = context._monitor_action
                action = QPushButton(label, self, objectName='IconButton')
                action.clicked.connect(lambda checked=False, ctx=context: self._open_records(ctx))
                self.actions.addWidget(action)

    def _open_records(self, context):
        self._dismiss()
        if context._active:
            context._monitor_action[1]()

    def _dismiss(self):
        self.hide()
        self.button.setFocus(Qt.PopupFocusReason)

    def _open_settings(self):
        self._dismiss()
        self.settingsRequested.emit()

    def eventFilter(self, watched, event):
        if watched is self.button and event.type() == QEvent.Hide:
            self.hide()
        return super().eventFilter(watched, event)

    def mousePressEvent(self, event):
        if self.button.rect().contains(self.button.mapFromGlobal(event.globalPosition().toPoint())):
            self.setAttribute(Qt.WA_NoMouseReplay)
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self._dismiss()
            event.accept()
        else:
            super().keyPressEvent(event)

    def hideEvent(self, event):
        self.button.setChecked(False)
        super().hideEvent(event)
