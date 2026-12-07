"""Import and export controls embedded in the data and storage settings."""
from datetime import date
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QMessageBox

from . import config, state_backup
from .settings_layout import SettingsSection
from .ui import ActionButton, HintLabel


class SettingsBackupPanel(SettingsSection):
    def __init__(self, state_provider, parent=None):
        super().__init__('设置与关注备份', parent)
        self.state_provider = state_provider
        hint = HintLabel('备份软件设置、快捷键和关注卡片，包含分组、顺序和置顶。账号登录、插件数据和本机文件不随备份导出。')
        hint.setWordWrap(True)
        self.grid.addWidget(hint, 0, 0, 1, 2)
        actions = QHBoxLayout()
        self.export_button = ActionButton('导出设置与关注…', self)
        self.export_button.clicked.connect(self.export_backup)
        self.import_button = ActionButton('导入备份…', self)
        self.import_button.clicked.connect(self.import_backup)
        actions.addWidget(self.export_button)
        actions.addWidget(self.import_button)
        actions.addStretch()
        self.grid.addLayout(actions, 1, 0, 1, 2)
        self.status = HintLabel('')
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        self.grid.addWidget(self.status, 2, 0, 1, 2)
        self.refresh_status()

    def refresh_status(self):
        if state_backup.pending_path(config.CONFIG_PATH).is_file():
            self.status.setText('已暂存备份，下次启动时恢复设置并合并关注。')
        self.status.setVisible(bool(self.status.text()))

    def _report(self, text):
        self.status.setText(text)
        self.status.show()

    def export_backup(self):
        proposed = Path.home() / f'DD监控室CE-备份-{date.today().isoformat()}.json'
        path, _ = QFileDialog.getSaveFileName(self, '导出设置与关注', str(proposed), '备份文件 (*.json)')
        if not path:
            return
        path = Path(path)
        if not path.suffix:
            path = path.with_suffix('.json')
        try:
            count = state_backup.export_backup(path, self.state_provider(), config.CONFIG_PATH)
        except (OSError, ValueError) as error:
            self._report(f'导出失败：{error}')
        else:
            self._report(f'已导出设置和 {count} 张关注卡片至 {path}')

    def import_backup(self):
        path, _ = QFileDialog.getOpenFileName(self, '导入设置与关注', str(Path.home()), '备份文件 (*.json)')
        if not path:
            return
        try:
            backup = state_backup.read_backup(path)
            count = len(backup['follows']['rooms'])
            confirmation = (f'下次启动时将恢复备份中的软件设置，并合并 {count} 张关注卡片。'
                            '已有关注会保留当前分组和顺序。')
            if state_backup.pending_path(config.CONFIG_PATH).is_file():
                confirmation += '\n这个备份将替换之前暂存的备份。'
            if QMessageBox.question(self, '导入设置与关注', confirmation,
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
            state_backup.stage_restore(config.CONFIG_PATH, backup)
        except (OSError, ValueError) as error:
            self._report(f'导入失败：{error}')
        else:
            self.refresh_status()
