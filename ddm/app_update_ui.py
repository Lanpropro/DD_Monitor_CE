"""Application update settings page and staged download actions."""
import json
from math import ceil
from pathlib import Path
import sys
import tempfile
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDesktopServices, QTextOption
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QTextBrowser, QVBoxLayout, QWidget
from . import config, online, update_delta, update_install, version
from .release_history import history_html
from .update_version import release_label, running_revision
from .online_tasks import OnlinePage
from .settings_layout import SettingsSection
from .ui import ActionButton, ToggleSwitch, page_header
from .update_progress_ui import UpdateProgress


class UpdateNotesBrowser(QTextBrowser):
    """Expand to the wrapped document height inside the settings scroll area."""

    def __init__(self):
        super().__init__()
        self.setObjectName('UpdateNotes')
        self.setFrameShape(QFrame.NoFrame)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.setOpenExternalLinks(True)
        self.document().setDocumentMargin(0)
        self.document().documentLayout().documentSizeChanged.connect(self._fit_document)

    def _fit_document(self, size):
        height = ceil(size.height())
        if height != self.height():
            self.setFixedHeight(height)

    def wheelEvent(self, event):
        event.ignore()


class UpdateActionProgress(UpdateProgress):
    """Size the action row for its visible control, not the hidden progress track."""
    def sizeHint(self):
        return self.stack.currentWidget().sizeHint()

    def minimumSizeHint(self):
        return self.stack.currentWidget().minimumSizeHint()


class AppUpdatePage(OnlinePage):
    releaseChecked = Signal(object)
    saveRequested = Signal()
    transferChanged = Signal(object)

    def __init__(self, settings=None, parent=None):
        super().__init__(parent)
        self.offer = None
        self._checked = False
        self.plan_path = ''
        self.install_requested = False
        self.download_state = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(14)
        root.addLayout(page_header('软件更新', ''))
        self.scroll = QScrollArea(self)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        self.scroll.setWidget(content)
        root.addWidget(self.scroll)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(16)
        self.version_section = SettingsSection('版本与更新')
        layout.addWidget(self.version_section)
        grid = self.version_section.grid
        self.current_version = QLabel('当前版本：' + version.VERSION)
        grid.addWidget(self.current_version, 0, 0, 1, 2)
        self.check = ActionButton('检查更新')
        self.check.clicked.connect(self.check_update)
        self.auto = ToggleSwitch('自动检查更新')
        self.auto.setChecked(bool((settings or {}).get('auto_update', False)))
        self.auto.setToolTip('启动时检查，之后每 12 小时检查一次。下载和重启由你确认。')
        auto_row = QHBoxLayout()
        auto_label = QLabel('自动检查更新')
        auto_label.setBuddy(self.auto)
        auto_label.setToolTip(self.auto.toolTip())
        auto_label.setWordWrap(True)
        auto_row.addWidget(auto_label, 1)
        auto_row.addWidget(self.auto)
        grid.addLayout(auto_row, 1, 0, 1, 2)
        self.action = ActionButton('下载更新')
        self.action.setObjectName('PrimaryButton')
        self.action.setProperty('updateAction', True)
        self.action.setEnabled(False)
        self.action.clicked.connect(self.download_update)
        actions = QHBoxLayout()
        self.update_actions = actions
        self.download_progress = UpdateActionProgress(self, button=self.action, alignment=Qt.AlignLeft)
        actions.addWidget(self.download_progress)
        actions.addWidget(self.check)
        actions.addStretch(1)
        grid.addLayout(actions, 2, 0, 1, 2)
        grid.addWidget(self.status, 3, 0, 1, 2)
        self.notes_section = SettingsSection('当前版本 ' + version.VERSION + ' 更新说明')
        layout.addWidget(self.notes_section)
        self.notes_title = self.notes_section.layout().itemAt(0).widget()
        self.notes_title.setWordWrap(True)
        self.notes = UpdateNotesBrowser()
        self.show_current_notes()
        self.release_button = ActionButton('打开发布页面')
        self.release_button.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl(f'https://github.com/{online.APP_REPOSITORY}/releases')))
        self.notes_section.grid.addWidget(self.release_button, 0, 0, 1, 2, Qt.AlignLeft)
        self.notes_section.grid.addWidget(self.notes, 1, 0, 1, 2)
        history = history_html(version.VERSION)
        if history:
            self.history_section = SettingsSection('历史更新')
            self.history = UpdateNotesBrowser()
            self.history.setHtml(history)
            self.history_section.grid.addWidget(self.history, 0, 0, 1, 2)
            layout.addWidget(self.history_section)
        layout.addStretch(1)
        if not getattr(sys, 'frozen', False):
            self.status.setText('源码版可检查更新，需从仓库获取新版。')
        message = update_install.result_message(config.REPO, config.data_root(), version.VERSION)
        if message:
            self.status.setText(message)
        self.busyChanged.connect(self._busy)
        self._busy(False)

    def _busy(self, busy):
        self.check.setEnabled(not busy and not self.plan_path)
        self.action.setEnabled(not busy and bool(self.plan_path or self.offer)
                               and bool(getattr(sys, 'frozen', False) or (self.offer or {}).get('source_only')))
        if busy:
            text, hint = (('正在下载…', '正在下载和校验更新包，请等待完成') if self.offer else
                          ('检查中…', '正在查询正式版本，请等待检查结果'))
        elif self.plan_path:
            text, hint = '重启并更新', '更新包已准备完成，点击保存设置并重启安装'
        elif (self.offer or {}).get('source_only'):
            text, hint = '查看源码更新', '打开正式发布说明；本地代码通过 Git 更新'
        elif sys.platform == 'darwin' and not getattr(sys, 'frozen', False):
            text, hint = '暂无源码更新' if self._checked else '请先检查更新', '查看正式版本和发布说明，通过 Git 更新源码'
        elif not getattr(sys, 'frozen', False):
            text, hint = '仅 EXE 版可更新', '当前为源码运行，请通过仓库更新源码'
        elif self.offer:
            text, hint = '下载更新', '下载并校验新版软件，完成后再确认重启安装'
        elif self._checked:
            text, hint = '已是最新版本', '未发现比当前版本更新的正式版本，无需下载'
        else:
            text, hint = '请先检查更新', '点击“检查更新”；如果检查失败，可重试或打开发布页面手动下载'
        self.action.setText(text)
        self.action.setToolTip(hint)

    def values(self):
        return {'auto_update': self.auto.isChecked()}

    def show_current_notes(self):
        self.notes_title.setText('当前版本 ' + version.VERSION + ' 更新说明')
        try:
            filename = 'RELEASE-v' + version.VERSION + '.md'
            path = Path(config.REPO) / 'docs' / 'releases' / filename
            if not path.is_file():
                path = Path(config.REPO) / filename
            notes = path.read_text(encoding='utf-8-sig')
        except OSError:
            notes = '本地无更新说明，可打开发布页面查看。'
        self.notes.setMarkdown(notes)

    def stop(self):
        cleanup = None
        if not self.install_requested:
            root = config.REPO
            cleanup = lambda result: update_install.discard_plan(result, root) if isinstance(result, str) and result else None
        super().stop(result_cleanup=cleanup)
        if not self.install_requested:
            if self.plan_path:
                update_install.discard_plan(self.plan_path, config.REPO)
            self.plan_path = ''

    def check_update(self):
        if self.jobs or self.stopping or self.plan_path:
            return
        self.offer = None
        self._checked = False
        self.show_current_notes()
        self.status.setText('正在检查正式版本…')
        def check(cancelled, progress):
            with online.session() as client:
                offer = online.app_release(client, version.VERSION, running_revision(config.REPO))
                notes = ''
                if offer is None:
                    try:
                        notes = online.release_notes(client, version.VERSION)
                    except (online.requests.RequestException, ValueError):
                        pass
                return offer, notes
        self.start(check, self._check_ready)

    def _check_ready(self, result):
        offer, notes = result
        self._release_ready(offer)
        if offer is None and notes:
            self.notes.setMarkdown(notes)

    def _release_ready(self, offer):
        self.offer = offer
        self._checked = True
        self._busy(bool(self.jobs))
        self.releaseChecked.emit(offer)
        if offer:
            self.notes_title.setText('新版 ' + release_label(offer) + ' 更新说明')
            self.notes.setMarkdown(offer.get('notes') or '此版本暂未提供更新说明。')
        else:
            self.show_current_notes()
        self.status.setText('发现新版 ' + release_label(offer) if offer else '当前已是最新正式版本。')
        if offer and offer.get('source_only'):
            self.status.setText('发现新版 ' + release_label(offer) + '；查看发布说明后通过 Git 更新本地源码。')
        elif offer and not getattr(sys, 'frozen', False):
            self.status.setText('发现新版 ' + release_label(offer) + '；源码版请从仓库更新，EXE 版可自动安装。')

    def download_update(self):
        if not self.jobs and not self.stopping and (self.offer or {}).get('source_only'):
            QDesktopServices.openUrl(QUrl(self.offer['release_url']))
            return
        if self.jobs or self.stopping or not getattr(sys, 'frozen', False):
            return
        if self.plan_path:
            self.install_requested = True
            self.saveRequested.emit()
            return
        if not self.offer:
            return
        offer = dict(self.offer)
        self._transfer_progress(dict(received=0, total=0 if offer.get('delta') else offer.get('size', 0), speed=0,
                                     percent=0, phase='downloading'))
        self.status.setText('正在下载新版软件…')
        def prepare(cancelled, progress):
            with tempfile.TemporaryDirectory(prefix='ddm-app-download-') as temporary, online.session() as client:
                return update_delta.download_and_prepare(offer, Path(temporary) / 'app.zip', client, cancelled,
                                                         progress, root=config.REPO, executable=sys.executable,
                                                         data_root=config.data_root())
        self.start(prepare, self._prepared)

    def _transfer_progress(self, state):
        self.download_state = dict(state)
        self.download_progress.set_state(state)
        expanded = state.get('phase') in ('downloading', 'verifying', 'failed')
        self.update_actions.setStretch(0, 1 if expanded else 0)
        self.update_actions.setStretch(2, 0 if expanded else 1)
        self.download_progress.updateGeometry()
        self.transferChanged.emit(self.download_state)

    def _progress(self, percent):
        if not self.stopping:
            self.status.setText('正在校验并准备更新…' if percent >= 100 else '正在下载更新包…')

    def _failed(self, payload):
        super()._failed(payload)
        if self.download_state:
            self._transfer_progress(dict(self.download_state, phase='failed', error=payload[1]))

    def _prepared(self, plan_path):
        plan = json.loads(Path(plan_path).read_text(encoding='utf-8'))
        self.plan_path = plan_path
        self._transfer_progress(dict(self.download_state, phase='ready', percent=100))
        self.action.setText('重启并更新')
        permission = ' 更新程序文件时将请求管理员授权；取消授权会保留原版本。' if plan.get('elevate') else ''
        self.status.setText('更新包已就绪。重启前会保存设置并结束录制。' + permission)
