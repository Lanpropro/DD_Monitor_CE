"""Settings plugins; owned page implementations with legacy exports in dialogs."""
import zipfile
from collections import deque
from PySide6.QtCore import QEvent, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QHBoxLayout, QLabel, QMessageBox,
    QLayout, QScrollArea, QSizePolicy, QTabWidget, QVBoxLayout, QWidget
)
from .plugin_action_ui import PluginActionButton, PluginDropOverlay, PluginNavigation
from .plugin_card_layout import PluginCardLayout
from . import theme
from .motion import AnimatedDialog
from .settings_window import SettingsTitleBar
from .ui import ActionButton, SettingsSurface, DisclosureButton, ElidedLabel, HintLabel, TitleLabel, ToggleSwitch, page_header as _page_head
from .search import matches_query
from .ui import LoadingPlaceholder


class PluginRemovePrompt(AnimatedDialog):
    def __init__(self, plugin_name, parent=None, *, icon_png=''):
        super().__init__(parent)
        self.setWindowTitle('删除插件')
        self.setWindowFlag(Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setObjectName('PluginRemovePrompt')
        self.setStyleSheet('#PluginRemovePrompt {background: palette(window); '
                           'border: 1px solid palette(dark); border-radius: 22px;}')
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 12, 20, 18)
        layout.setSpacing(14)
        self.titlebar = SettingsTitleBar(self)
        self.titlebar.setMinimumHeight(38)
        self.titlebar.row.setContentsMargins(0, 0, 0, 0)
        self.titlebar.breadcrumb.setText(self.windowTitle())
        self.titlebar.close_button.setAccessibleName('关闭删除插件确认')
        self.titlebar.close_button.setToolTip('取消删除')
        layout.addWidget(self.titlebar)
        self.identity = QWidget(self)
        identity_layout = QHBoxLayout(self.identity)
        identity_layout.setContentsMargins(0, 0, 0, 0)
        identity_layout.setSpacing(10)
        if icon_png:
            from .plugin_store_ui import PluginStoreLogo
            icon = PluginStoreLogo({'icon_png': icon_png}, self.identity)
            identity_layout.addWidget(icon)
            icon.setVisible(not icon.pixmap.isNull())
        self.plugin_title = TitleLabel(plugin_name, self.identity)
        self.plugin_title.setTextFormat(Qt.PlainText)
        self.plugin_title.setWordWrap(True)
        identity_layout.addWidget(self.plugin_title, 1)
        layout.addWidget(self.identity)
        self.detail = HintLabel('将删除此插件及其文件。\n已加载的插件将在重启后停止运行。')
        self.detail.setTextFormat(Qt.PlainText)
        layout.addWidget(self.detail)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_button = ActionButton('取消')
        self.cancel_button.setDefault(True)
        self.cancel_button.clicked.connect(self.reject)
        buttons.addWidget(self.cancel_button)
        self.delete_button = ActionButton('删除')
        self.delete_button.setObjectName('DangerButton')
        self.delete_button.setAutoDefault(False)
        self.delete_button.clicked.connect(self.accept)
        buttons.addWidget(self.delete_button)
        layout.addLayout(buttons)
        self.cancel_button.setFocus()

    def show_error(self, error):
        self.setWindowTitle('删除插件失败')
        self.titlebar.breadcrumb.setText(self.windowTitle())
        self.titlebar.close_button.setAccessibleName('关闭删除失败提示')
        self.titlebar.close_button.setToolTip('关闭')
        self.identity.hide()
        self.detail.setText(str(error))
        self.delete_button.hide()
        self.cancel_button.setText('关闭')
        self.cancel_button.setFocus()
        self.exec()


class PluginSettingsPage(QWidget):
    """按现有插件接口展示元数据和下次启动的启用选择。"""

    changed = Signal()
    accountSettingsRequested = Signal(object)

    def __init__(self, manager=None, parent=None, *, include_preview=False, defer_store=False, defer_installed=False):
        super().__init__(parent)
        self.manager = manager
        self.setAcceptDrops(True)
        self.setObjectName("SettingsPage")
        self.checks = {}
        self.card_details = {}
        self.update_buttons = {}
        self._installed_progress = {}
        self._detail_buttons = {}
        self._details = {}
        self._installed_entries = {}
        self._installed_cards = {}
        self._installed_authors = {}
        self._available_update_ids = set()
        self._pending_installed = deque()
        self._category_active = True
        self._card_timer = QTimer(self)
        self._card_timer.setSingleShot(True)
        # Yield to the event loop between pairs without adding a fixed wait per batch.
        self._card_timer.setInterval(0)
        self._card_timer.timeout.connect(self._build_installed_cards)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        actions = QHBoxLayout()
        actions.addLayout(_page_head("插件", ""))
        self.plugin_preview = ToggleSwitch('接收插件 Preview 更新')
        self.plugin_preview.setChecked(include_preview)
        self.plugin_preview.setToolTip('开启后，插件商店和后台更新检查也会查找 Preview。')
        preview_label = QLabel('接收插件 Preview 更新')
        preview_label.setBuddy(self.plugin_preview)
        preview_label.setToolTip(self.plugin_preview.toolTip())
        preview_label.setWordWrap(True)
        preview_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        actions.addWidget(preview_label, 1)
        actions.addWidget(self.plugin_preview)
        layout.addLayout(actions)

        self.install_button = PluginActionButton('装载插件')
        self.install_button.setToolTip('支持 ZIP 插件包及内含插件 ZIP 的 EXE，可拖入此页安装。')
        self.install_button.clicked.connect(self._install)
        self.segments = PluginNavigation(self.install_button)
        layout.addWidget(self.segments)
        self.drop_overlay = PluginDropOverlay(self)

        from .online_ui import PluginBrowserToolbar, PluginStorePage
        # Attach empty containers first. Reparenting populated tabs repolishes every card.
        self.tabs = QTabWidget(self)
        self.tabs.setObjectName("PluginTabs")
        self.tabs.tabBar().hide()
        layout.addWidget(self.tabs, 1)
        installed_page = QWidget()
        self.tabs.addTab(installed_page, "已安装")
        installed_page_layout = QVBoxLayout(installed_page)
        installed_page_layout.setContentsMargins(0, 0, 4, 8)
        self.installed_browser = PluginBrowserToolbar(installed_page, ('全部插件', '已启用', '已禁用', '可更新'))
        installed_page_layout.addWidget(self.installed_browser)
        self.installed_browser.search.textChanged.connect(self._filter_installed)
        self.installed_browser.filter.currentIndexChanged.connect(self._filter_installed)
        self.installed_browser.sort.currentIndexChanged.connect(self._filter_installed)
        scroll = QScrollArea(installed_page)
        self.installed_scroll = scroll
        scroll.setObjectName("PluginScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        installed_layout = QVBoxLayout(content)
        installed_layout.setContentsMargins(0, 0, 4, 12)
        self.cards = PluginCardLayout()
        self.cards.setContentsMargins(0, 0, 0, 0)
        installed_layout.addLayout(self.cards)
        self.empty = QLabel('暂无已安装插件。', content)
        self.empty.setObjectName('SettingsHint')
        self.empty.setWordWrap(True)
        installed_layout.addWidget(self.empty)
        installed_layout.addStretch(1)
        scroll.setWidget(content)
        self.installed_loading = LoadingPlaceholder('正在准备已安装插件…', installed_page)
        self.installed_loading.hide()
        installed_page_layout.addWidget(self.installed_loading, 1)
        installed_page_layout.addWidget(scroll, 1)
        entries = manager.catalog() if manager else []
        self._initial_enabled = {entry["id"]: entry["enabled"] for entry in entries}
        self._files_changed = any(entry["status"] == "待重启" or entry.get('pending_removal')
                                  for entry in entries) or bool(
            getattr(manager, "_removed", None))
        from .plugin_updates import pending_versions
        self._files_changed = self._files_changed or bool(manager and pending_versions(manager))
        self._prepare_installed(entries, defer_installed)
        self.store_page = PluginStorePage(manager, self.tabs, include_preview=include_preview,
                                         defer_cards=defer_store)
        # Keep the tab pages for Ctrl+Tab, settings search and external store navigation.
        self.tabs.addTab(self.store_page, "插件商店")
        self.tabs.currentChanged.connect(self._store_tab_changed)
        self.segments.valueChanged.connect(lambda key: self.tabs.setCurrentIndex(1 if key == 'store' else 0))
        self.store_page.installed.connect(self._store_installed)
        self.store_page.offersChanged.connect(self._show_update_notes)
        self.store_page.controlsChanged.connect(self._sync_update_buttons)
        self._show_update_notes(self.store_page.offers)
        self._package_drop_targets = (self.install_button, self.installed_scroll.viewport(), self.store_page.scroll.viewport(),
                                      self.installed_browser.search, self.store_page.search)
        for target in self._package_drop_targets:
            target.setAcceptDrops(True)
            target.installEventFilter(self)

    def showEvent(self, event):
        super().showEvent(event)
        self._schedule_cards()
        self.store_page.open_catalog()

    def stop(self):
        self._card_timer.stop()
        self.store_page.stop()

    def navigation_changed(self, index):
        # The worker can hide the native host without sending a QWidget hide event.
        from .settings_pages import PAGE_INDEX
        self._category_active = index == PAGE_INDEX['plugins']
        self._schedule_cards()

    def _schedule_cards(self):
        if not self._pending_installed:
            return
        active = self._category_active and not self.store_page.stopping
        self.installed_loading.setVisible(active)
        if active and self.isVisible() and self.tabs.currentIndex() == 0:
            self._card_timer.start()
        else:
            self._card_timer.stop()

    def _prepare_installed(self, entries, defer):
        # Autosave snapshots the complete selection as soon as the page is created.
        # Only the expensive card bodies can wait for a visible installed tab.
        for entry in entries:
            self._add_check(entry)
        if defer and len(entries) > 2:
            self._pending_installed.extend(self.checks)
            self._set_installed_loading(True)
        else:
            for entry in entries:
                self._add_card(entry)

    def _set_installed_loading(self, waiting):
        self.installed_loading.setVisible(waiting and self._category_active)
        self.installed_browser.count.setVisible(not waiting)
        self.installed_scroll.setVisible(not waiting)

    def _build_installed_cards(self):
        offers = {offer['id']: offer for offer in self.store_page.offers}
        for _ in range(min(2, len(self._pending_installed))):
            key = self._pending_installed.popleft()
            entry = self._installed_entries[key]
            self._add_card(entry)
            # Style the author before measuring so it doesn't invalidate the whole list on reveal.
            self._installed_authors[key].set_credit(entry, offers.get(key))
            self._installed_cards[key].minimumSizeHint()
        if self._pending_installed:
            self._schedule_cards()
            return
        self._sync_update_buttons(refilter=True)
        self._set_installed_loading(False)

    def values(self):
        return {'plugin_preview_updates': self.plugin_preview.isChecked()}

    def _store_tab_changed(self, index):
        self.segments.setValue('store' if index == 1 else 'installed')
        self._schedule_cards()
        if index == 1:
            self.store_page.open_catalog()

    def _store_installed(self, plugin_id):
        from .plugin_updates import pending_versions
        pending = pending_versions(self.manager)
        entries = self.manager.catalog()
        expanded = [key for key, button in self._detail_buttons.items() if button.isChecked()]
        previous = {key: check.isChecked() for key, check in self.checks.items()}
        building = bool(self._pending_installed)
        self._card_timer.stop()
        for key in self._pending_installed:
            self.checks[key].deleteLater()
        self._pending_installed.clear()
        self.checks = {}
        self.card_details = {}
        self.update_buttons = {}
        self._installed_progress = {}
        self._detail_buttons = {}
        self._details = {}
        while self.cards.count():
            self.cards.takeAt(0)
        for card in self._installed_cards.values():
            card.deleteLater()
        self._installed_entries = {}
        self._installed_cards = {}
        self._installed_authors = {}
        for entry in entries:
            if not entry.get('pending_removal'):
                entry["enabled"] = previous.get(entry["id"], entry["enabled"])
            if entry["id"] in pending:
                entry["status"] = "更新至 " + pending[entry["id"]] + " · 待重启"
        self._prepare_installed(entries, building)
        if building:
            if self._pending_installed:
                self._schedule_cards()
            else:
                self._set_installed_loading(False)
        self._files_changed = True
        self._show_update_notes(self.store_page.offers)
        self.changed.emit()
        for key in expanded:
            if key in self._detail_buttons:
                self._detail_buttons[key].setChecked(True)

    def _show_update_notes(self, offers):
        # A catalog refresh can also change authors of already prepared cards.
        metadata = {offer['id']: offer for offer in offers}
        for plugin_id in self.card_details:
            self._installed_authors[plugin_id].set_credit(self._installed_entries[plugin_id], metadata.get(plugin_id))
        self._sync_update_buttons(refilter=True)

    def _sync_update_buttons(self, *, refilter=False):
        if self._pending_installed:
            return
        from .update_offers import available_plugin_updates
        from .plugin_updates import pending_versions
        pending = pending_versions(self.manager) if self.manager else {}
        offers = {offer['id'] for offer in
                  available_plugin_updates(self._installed_entries, pending, self.store_page.offers)}
        refilter = refilter or offers != self._available_update_ids
        self._available_update_ids = offers
        running = {task.key: task for task in self.store_page.jobs}
        for plugin_id, button in self.update_buttons.items():
            task = running.get(plugin_id)
            button.setVisible(plugin_id in offers or plugin_id in pending)
            button.setEnabled(plugin_id in offers and None not in running and task is None)
            button.setText(('校验/解压中' if task.percent >= 100 else '下载中…')
                           if task else ('待重启' if plugin_id in pending else '更新'))
            state = self.store_page.downloads.states.get(plugin_id)
            if state:
                self._installed_progress[plugin_id].set_state(state)
        if refilter:
            self._filter_installed(reset_scroll=False)

    def _filter_installed(self, *_args, reset_scroll=True):
        if self._pending_installed:
            return
        query = self.installed_browser.search.text()
        scope = self.installed_browser.filter.currentIndex()
        metadata = {offer['id']: offer for offer in self.store_page.offers}
        visible = []
        for plugin_id, entry in self._installed_entries.items():
            enabled = self.checks[plugin_id].isChecked()
            text = ' '.join(str(entry.get(key) or '') for key in ('id', 'name', 'description', 'author'))
            text += ' ' + str(metadata.get(plugin_id, {}).get('author') or '')
            matches = matches_query(text, query)
            matches = matches and (scope == 0 or (scope == 1 and enabled)
                or (scope == 2 and not enabled) or (scope == 3 and plugin_id in self._available_update_ids))
            self._installed_cards[plugin_id].setVisible(matches)
            status = entry['status']
            if not entry.get('pending_removal') and enabled != self._initial_enabled.get(plugin_id, entry['enabled']):
                status += ' · 重启后' + ('启用' if enabled else '禁用')
            self.card_details[plugin_id][1].setText(status)
            self.card_details[plugin_id][1].setToolTip(
                status + '\n' + entry['reason'] if entry.get('pending_removal') else status)
            if matches:
                visible.append(entry)
        order = self.installed_browser.sort.currentIndex()
        if order == 1:
            visible.sort(key=lambda entry: (entry['name'].casefold(), entry['id']))
        elif order == 2:
            visible.sort(key=lambda entry: (entry['id'] not in self._available_update_ids, entry['name'].casefold(), entry['id']))
        position = self.installed_scroll.verticalScrollBar().value()
        while self.cards.count():
            self.cards.takeAt(0)
        for entry in visible:
            self.cards.addWidget(self._installed_cards[entry['id']])
        self.cards.fit_columns(self.installed_scroll.viewport().width() - 4)
        self.installed_browser.count.setText(f'{len(visible)} / {len(self._installed_entries)} 个插件')
        self.empty.setText('没有符合条件的已安装插件。' if self._installed_entries else '暂无已安装插件。')
        self.empty.setVisible(not visible)
        self.installed_scroll.verticalScrollBar().setValue(0 if reset_scroll else position)

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is self.installed_scroll.viewport() and kind == QEvent.Resize:
            if event.size().width() != event.oldSize().width():
                self.cards.fit_columns(event.size().width() - 4)
        elif watched in self._package_drop_targets:
            if kind == QEvent.DragLeave:
                self.dragLeaveEvent(event)
                return True
            if kind in (QEvent.DragEnter, QEvent.DragMove, QEvent.Drop) and event.mimeData().hasUrls():
                if kind == QEvent.Drop:
                    self.dropEvent(event)
                else:
                    self.dragEnterEvent(event)
                return True
        return super().eventFilter(watched, event)

    def _installed_selection_changed(self, _checked):
        self._filter_installed(reset_scroll=False)
        self.changed.emit()

    def _show_installed_details(self, plugin_id):
        self._detail_buttons[plugin_id].setChecked(True)
        return self._details[plugin_id]

    def _toggle_details(self, plugin_id, expanded):
        button = self._detail_buttons[plugin_id]
        button.setText('收起' if expanded else '详情')
        if expanded and plugin_id not in self._details:
            from .plugin_details_ui import PluginDetailsPanel
            entry = dict(self._installed_entries[plugin_id], enabled=self.checks[plugin_id].isChecked())
            offer = next((offer for offer in self.store_page.offers if offer['id'] == plugin_id), entry)
            card = self._installed_cards[plugin_id]
            panel = PluginDetailsPanel(self, offer, installed_entry=entry, parent=card)
            panel.collapsed.connect(lambda: button.setChecked(False))
            card.layout().insertWidget(1, panel)
            self._details[plugin_id] = panel
        panel = self._details.get(plugin_id)
        if panel is not None:
            if expanded:
                panel.refresh_action()
            panel.setVisible(expanded)
            panel.updateGeometry()

    def _update_plugin(self, plugin_id):
        offer = next((offer for offer in self.store_page.offers if offer['id'] == plugin_id), None)
        if offer:
            self.update_buttons[plugin_id].clearFocus()
            self.store_page.install_offer(offer)

    def _add_check(self, entry):
        self._installed_entries[entry['id']] = dict(entry)
        check = ToggleSwitch('启用 ' + entry['name'], self.installed_scroll.widget())
        check.setText('启用')
        check.setAccessibleDescription('启用或停用更改在重启后生效')
        check.setChecked(entry["enabled"])
        check.setEnabled(not entry.get('pending_removal'))
        self.checks[entry["id"]] = check
        check.toggled.connect(self._installed_selection_changed)

    def _add_card(self, entry):
        card = SettingsSurface(self.installed_scroll.widget())
        card.setObjectName("PluginCard")
        card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self._installed_cards[entry['id']] = card
        body = QVBoxLayout(card)
        body.setSizeConstraint(QLayout.SetMinimumSize)
        body.setAlignment(Qt.AlignTop)
        body.setContentsMargins(14, 10, 14, 14)
        body.setSpacing(8)
        summary = QVBoxLayout()
        summary.setSpacing(4)
        from .plugin_store_ui import plugin_card_header
        name = entry["name"] + ("  v" + entry["version"] if entry["version"] else "")
        header, credit = plugin_card_header(card, entry, name)
        self._installed_authors[entry['id']] = credit
        summary.addLayout(header)
        body.addLayout(summary)
        check = self.checks[entry['id']]
        enabled_label = QLabel('启用')
        enabled_label.setBuddy(check)
        header.addWidget(enabled_label)
        header.addWidget(check)
        update = PluginActionButton("更新")
        update.setMinimumWidth(update.fontMetrics().horizontalAdvance('校验/解压中') + 28)
        update.hide()
        update.clicked.connect(lambda: self._update_plugin(entry["id"]))
        self.update_buttons[entry["id"]] = update
        remove = PluginActionButton("删除")
        remove.setEnabled(not entry.get('pending_removal'))
        remove.clicked.connect(lambda: self._remove(entry["id"], card))
        details = DisclosureButton(card)
        details.setText('详情')
        details.setObjectName('PluginDetailsButton')
        details.setAccessibleName('查看 ' + entry['name'] + ' 的详情')
        details.toggled.connect(lambda checked: self._toggle_details(entry['id'], checked))
        self._detail_buttons[entry['id']] = details
        description = ElidedLabel(' '.join((entry["description"] or "暂无说明").split()))
        description.setObjectName('SettingsHint')
        description.setTextFormat(Qt.PlainText)
        description.setToolTip(entry['description'])
        summary.addWidget(description)
        status = ElidedLabel(entry['status'])
        status.setObjectName("SettingsHint")
        status.setTextFormat(Qt.PlainText)
        summary.addWidget(status)
        from .update_progress_ui import UpdateProgress
        progress = UpdateProgress(card, button=update)
        self._installed_progress[entry['id']] = progress
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(progress, 1)
        for plugin in getattr(self.manager, 'plugins', ()):
            context = plugin.context
            if (context is None or context.name != entry['id'] or entry.get('pending_removal')
                    or not callable(getattr(self.manager.window, 'open_login', None))):
                continue
            for kind, owner in self.manager._platform_owner.items():
                platform = context.platform(kind)
                if owner == context.name and getattr(platform, 'playback_account', None) is not None:
                    button = PluginActionButton((platform.label or kind) + '账号设置')
                    button.clicked.connect(lambda checked=False, ctx=context, k=kind:
                                           self.accountSettingsRequested.emit(lambda: ctx.open_platform_account(k)))
                    body.addWidget(button, 0, Qt.AlignRight)
        for context, ui in getattr(self.manager, '_plugin_ui', {}).items():
            if context.name == entry['id'] and not entry.get('pending_removal'):
                for page_id, (title, _) in ui.pages.items():
                    button = PluginActionButton(title)
                    button.clicked.connect(lambda checked=False, owner=ui, key=page_id:
                                           self.manager.run_action(lambda: owner.open_page(key, parent=self)))
                    body.addWidget(button, 0, Qt.AlignRight)
        actions.addWidget(details)
        actions.addWidget(remove)
        body.addLayout(actions)
        self.card_details[entry["id"]] = (description, status, entry['description'])
        # _filter_installed inserts cards once in the requested sort order.

    def _remove(self, plugin_id, card):
        if self.manager is None:
            return
        entry = self._installed_entries[plugin_id]
        prompt = PluginRemovePrompt(entry['name'], self, icon_png=entry.get('icon_png', ''))
        try:
            if prompt.exec() != PluginRemovePrompt.Accepted:
                return
            try:
                removed = self.manager.remove_plugin(plugin_id)
            except (OSError, ValueError) as error:
                prompt.show_error(error)
                return
            if removed is False:
                self._store_installed(plugin_id)
                self.store_page.show_offers(self.store_page.offers)
                self.store_page.offersChanged.emit(self.store_page.offers)
                from .online_ui import show_result
                show_result(self.window(), '插件文件暂时无法删除。点击「重启以应用」后将自动继续卸载。')
                return
        finally:
            prompt.deleteLater()
        del self.checks[plugin_id]
        self.card_details.pop(plugin_id, None)
        self.update_buttons.pop(plugin_id, None)
        self._installed_entries.pop(plugin_id, None)
        self._installed_cards.pop(plugin_id, None)
        self._installed_authors.pop(plugin_id, None)
        self._installed_progress.pop(plugin_id, None)
        self._detail_buttons.pop(plugin_id, None)
        self._details.pop(plugin_id, None)
        self.cards.removeWidget(card)
        card.deleteLater()
        self.store_page.show_offers(self.store_page.offers)
        self.store_page.offersChanged.emit(self.store_page.offers)
        self._files_changed = True
        self.changed.emit()
        self._filter_installed(reset_scroll=False)

    def _package_paths(self, event):
        if self.manager is None or not event.possibleActions() & Qt.CopyAction:
            return []
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        return [path for path in paths if path.lower().endswith(('.zip', '.exe'))]

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self.drop_overlay.isHidden():
            self.drop_overlay.setGeometry(self.rect())

    def hideEvent(self, event):
        self._card_timer.stop()
        self.drop_overlay.hide()
        super().hideEvent(event)

    def dragEnterEvent(self, event):
        accepted = bool(self._package_paths(event))
        if accepted:
            self.drop_overlay.show_drag()
        else:
            self.drop_overlay.hide()
        self._accept_package_drop(event, accepted)

    def dropEvent(self, event):
        paths = self._package_paths(event)
        self.drop_overlay.hide()
        self._accept_package_drop(event, bool(paths))
        for path in paths:
            self._install_archive(path)

    @staticmethod
    def _accept_package_drop(event, accepted):
        if accepted:
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        self.dragEnterEvent(event)

    def dragLeaveEvent(self, event):
        self.drop_overlay.hide()
        event.accept()

    def _install(self):
        archive, _ = QFileDialog.getOpenFileName(self, "装载插件", "", "插件包 (*.zip *.exe)")
        self._install_archive(archive)

    def _install_archive(self, archive):
        if not archive or self.manager is None:
            return
        if not zipfile.is_zipfile(archive):
            QMessageBox.warning(self, "装载插件失败",
                                "此文件不是兼容插件包。需要 ZIP，或内含 ZIP 的 EXE，且包含 plugin.json 和 plugin.py。")
            return
        try:
            plugin_id = self.manager.install_zip(archive)
        except (OSError, ValueError, zipfile.BadZipFile) as error:
            QMessageBox.warning(self, "装载插件失败", str(error))
            return
        entry = next(item for item in self.manager.catalog() if item["id"] == plugin_id)
        self._add_check(entry)
        self._add_card(entry)
        self.store_page.show_offers(self.store_page.offers)
        self.store_page.offersChanged.emit(self.store_page.offers)
        self._files_changed = True
        self.changed.emit()
        from .online_ui import show_result
        show_result(self.window(), "插件已安装")

    def needs_restart(self):
        return self._files_changed or {
            key: check.isChecked() for key, check in self.checks.items()
        } != self._initial_enabled

    def enabled_plugins(self):
        return None if all(check.isChecked() for check in self.checks.values()) else [
            name for name, check in self.checks.items() if check.isChecked()]
