"""Settings entry point for opening and relocating personal data."""
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QScrollArea, QVBoxLayout, QWidget,
)

from . import config, data_paths
from .cache_settings import ImageCachePanel
from .cache_cleanup_ui import ExtraCachePanel
from .settings_layout import SettingsSection
from .tile_screenshot import screenshot_directory
from .ui import ActionButton, HintLabel, page_header


class DataSettingsPage(QWidget):
    changed = Signal()

    def __init__(self, settings=None, parent=None, *, state_provider=None):
        super().__init__(parent)
        self.setObjectName('SettingsPage')
        self.target = None
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(14)
        root.addLayout(page_header('数据与存储', ''))
        self.scroll = QScrollArea(self)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        self.scroll.setWidget(content)
        root.addWidget(self.scroll, 1)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(16)

        directory = SettingsSection('数据目录')
        hint = HintLabel('配置、关注与布局、登录账号、用户插件、皮肤、缓存和日志保存在下方目录。录制文件使用录制设置中的保存位置。')
        hint.setWordWrap(True)
        directory.grid.addWidget(hint, 0, 0, 1, 2)
        directory.grid.addWidget(QLabel('当前数据目录'), 1, 0, 1, 2)
        self.path = QLabel(config.data_root())
        self.path.setWordWrap(True)
        self.path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        directory.grid.addWidget(self.path, 2, 0, 1, 2)
        buttons = QHBoxLayout()
        self.open_button = ActionButton('打开数据目录')
        self.open_button.clicked.connect(self.open_folder)
        self.move_button = ActionButton('迁移数据目录…')
        self.move_button.clicked.connect(self.choose_target)
        buttons.addWidget(self.open_button)
        buttons.addWidget(self.move_button)
        buttons.addStretch(1)
        directory.grid.addLayout(buttons, 3, 0, 1, 2)
        self._idle_status = config.DATA_MIGRATION_ERROR or '请选择空文件夹。'
        self.status = HintLabel(self._idle_status)
        self.status.setWordWrap(True)
        directory.grid.addWidget(self.status, 4, 0, 1, 2)
        layout.addWidget(directory)

        from .settings_backup_ui import SettingsBackupPanel
        self.backup = SettingsBackupPanel(state_provider or config.load, self)
        layout.addWidget(self.backup)

        screenshot = SettingsSection('直播快照')
        self.screenshot_directory = QLineEdit(str((settings or {}).get('screenshot_dir') or ''))
        self.screenshot_directory.setReadOnly(True)
        self.screenshot_directory.setPlaceholderText(str(screenshot_directory()))
        self.screenshot_directory.textChanged.connect(self.changed)
        label = QLabel('截图保存目录')
        label.setBuddy(self.screenshot_directory)
        self.screenshot_directory.setAccessibleName(label.text())
        screenshot.grid.addWidget(label, 0, 0, 1, 2)
        screenshot.grid.addWidget(self.screenshot_directory, 1, 0, 1, 2)
        actions = QHBoxLayout()
        self.open_screenshot_button = ActionButton('打开快照目录')
        self.open_screenshot_button.clicked.connect(self.open_screenshot_folder)
        self.browse_screenshot_button = ActionButton('浏览…')
        self.browse_screenshot_button.setAccessibleName('选择截图保存目录')
        self.browse_screenshot_button.clicked.connect(self._browse_screenshot_directory)
        self.restore_screenshot_button = ActionButton('恢复默认')
        self.restore_screenshot_button.setAccessibleName('恢复默认截图保存目录')
        self.restore_screenshot_button.clicked.connect(self.screenshot_directory.clear)
        for button in (self.open_screenshot_button, self.browse_screenshot_button, self.restore_screenshot_button):
            actions.addWidget(button)
        actions.addStretch(1)
        screenshot.grid.addLayout(actions, 2, 0, 1, 2)
        layout.addWidget(screenshot)

        self.image_cache = ImageCachePanel(self)
        layout.addWidget(self.image_cache)
        self.extra_cache = ExtraCachePanel(self)
        layout.addWidget(self.extra_cache)
        layout.addStretch(1)

    def open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(config.data_root()))

    def values(self):
        return {'screenshot_dir': self.screenshot_directory.text()}

    def _browse_screenshot_directory(self):
        directory = QFileDialog.getExistingDirectory(self, '选择截图保存目录',
                                                      str(screenshot_directory(self.screenshot_directory.text())))
        if directory:
            self.screenshot_directory.setText(directory)

    def open_screenshot_folder(self):
        directory = screenshot_directory(self.screenshot_directory.text())
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            QMessageBox.warning(self, '打开快照目录失败', str(error))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory)))

    def cancel_target(self):
        self.target = None
        self.status.setText(self._idle_status)

    def set_target(self, target):
        try:
            self.target = data_paths.validate_target(config.data_root(), target, config.REPO)
        except (OSError, ValueError) as error:
            self.target = None
            self.status.setText(str(error))
            self.changed.emit()
            return False
        self.status.setText(f'重启后迁移至：{self.target}\n原文件保留，录制文件不会移动。')
        self.changed.emit()
        return True

    def choose_target(self):
        target = QFileDialog.getExistingDirectory(self, '选择空的数据文件夹', str(Path(config.data_root()).parent))
        if target:
            self.set_target(target)

    def prepare(self):
        if self.target is None:
            return True
        try:
            data_paths.schedule_migration(config.REPO, config.data_root(), self.target)
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
            return False
        return True
