"""Plugin catalog browsing, details and install/update actions."""
import time
import math
from PySide6.QtCore import QEvent, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPainter, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLayout, QLineEdit, QScrollArea, QSizePolicy, QVBoxLayout, QWidget
from .plugin_card_layout import PluginCardLayout
from .plugin_catalog_api import plugin_catalog_path, plugin_catalog_retry_at
from .plugin_icons import decode_catalog_icon
from . import config, online, plugin_updates, theme, version
from .ui import SelectControl, SettingsSurface, DisclosureButton, ElidedLabel
from .update_notice import set_update_dot
from .update_offers import available_plugin_updates
from .update_version import plugin_version_key
from .online_tasks import OnlinePage
from .plugin_details_ui import PluginDetailsPanel
from .search import matches_query
from .plugin_action_ui import PluginActionButton, paint_placeholder

# Compatibility export; details are now embedded widgets.
PluginDetailsDialog = PluginDetailsPanel


class PluginStoreLogo(QWidget):
    def __init__(self, offer, parent):
        super().__init__(parent)
        self.setObjectName('PluginStoreLogo')
        self.setFixedSize(36, 36)
        self.offer = offer
        self.pixmap = QPixmap()
        data = decode_catalog_icon(offer.get('icon_png'))
        if data:
            self.pixmap.loadFromData(data, 'PNG')

    def paintEvent(self, event):
        painter = QPainter(self)
        if self.pixmap.isNull():
            paint_placeholder(painter, self.offer)
        else:
            size = self.pixmap.size().scaled(QSize(32, 32), Qt.KeepAspectRatio)
            rect = QRectF(0, 0, size.width(), size.height())
            rect.moveCenter(QRectF(self.rect()).center())
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            painter.drawPixmap(rect, self.pixmap, QRectF(self.pixmap.rect()))


class PluginBrowserToolbar(QWidget):
    def __init__(self, parent, states):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.search_row = QHBoxLayout()
        self.search = QLineEdit(self)
        self.search.setObjectName('Search')
        self.search.setPlaceholderText('搜索插件名称、功能或作者')
        self.search.setAccessibleName('搜索插件')
        self.search.setClearButtonEnabled(True)
        self.search_row.addWidget(self.search, 1)
        layout.addLayout(self.search_row)
        filters = QHBoxLayout()
        self.filter = SelectControl(self)
        self.filter.addItems(states)
        self.filter.setAccessibleName('按状态筛选插件')
        filters.addWidget(self.filter)
        self.sort = SelectControl(self)
        self.sort.addItems(('默认排序', '名称排序', '更新优先'))
        self.sort.setAccessibleName('插件排序')
        filters.addWidget(self.sort)
        filters.addStretch()
        self.count = QLabel(self)
        self.count.setObjectName('SettingsHint')
        filters.addWidget(self.count)
        layout.addLayout(filters)


class PluginStorePage(OnlinePage):
    installed = Signal(str)
    offersChanged = Signal(object)
    controlsChanged = Signal()

    def __init__(self, manager, parent=None, *, include_preview=False):
        super().__init__(parent)
        self.manager = manager
        from .plugin_downloads import PluginDownloads
        self.downloads = PluginDownloads(manager, self)
        self._owns_downloads = True
        self.downloads.changed.connect(self._download_changed)
        self.downloads.installed.connect(self._installed)
        self._progress_widgets = {}
        self.offers = []
        self.buttons = {}
        self._offer_cards = {}
        self._detail_buttons = {}
        self._details = {}
        self._display_offers = []
        self._installed_ids = set()
        self._update_ids = set()
        self.seen_versions = {}
        self.include_preview = include_preview
        self.cache_path = plugin_catalog_path(config.data_root(), include_preview)
        self._checked_at = 0
        self._retry_at = 0
        self._catalog_loaded = False
        self._catalog_refreshing = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 10, 4, 8)
        self.refresh = PluginActionButton('刷新插件商店')
        refresh_width = max(self.refresh.fontMetrics().horizontalAdvance(text)
                            for text in ('刷新插件商店', '刷新中…')) + 54
        self.refresh.setFixedWidth(refresh_width)
        self.refresh.clicked.connect(lambda: self.refresh_catalog(force=True, manual=True))
        self.browser = PluginBrowserToolbar(self, ('全部插件', '未安装', '已安装', '可更新'))
        self.search, self.filter, self.sort, self.count = (
            self.browser.search, self.browser.filter, self.browser.sort, self.browser.count)
        self.browser.search_row.addWidget(self.refresh)
        layout.addWidget(self.browser)
        layout.addWidget(self.status)
        self.open_release = PluginActionButton('打开发布页面')
        self.open_release.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl(f'https://github.com/{online.PLUGIN_REPOSITORY}/releases')))
        self.open_release.hide()
        layout.addWidget(self.open_release, 0, Qt.AlignLeft)
        self.scroll = QScrollArea(self)
        self.scroll.setObjectName('PluginScroll')
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 4, 12)
        self.cards = PluginCardLayout()
        content_layout.addLayout(self.cards)
        self.empty = QLabel('没有符合条件的插件，请尝试其他关键词或筛选条件。', content)
        self.empty.setObjectName('SettingsHint')
        self.empty.setWordWrap(True)
        content_layout.addWidget(self.empty)
        content_layout.addStretch(1)
        self.scroll.setWidget(content)
        layout.addWidget(self.scroll, 1)
        self.search.textChanged.connect(self._filter_offers)
        self.filter.currentIndexChanged.connect(self._filter_offers)
        self.sort.currentIndexChanged.connect(self._filter_offers)
        self._filter_offers()
        self.scroll.viewport().installEventFilter(self)
        self.busyChanged.connect(self._busy)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(online.CATALOG_CHECK_SECONDS * 1000)
        self._refresh_timer.timeout.connect(self.open_catalog)
        self._retry_timer = QTimer(self)
        self._retry_timer.setSingleShot(True)
        self._retry_timer.setTimerType(Qt.PreciseTimer)
        self._retry_timer.timeout.connect(lambda: self.refresh_catalog(force=True, manual=True))
        cached = online.load_plugin_cache(self.cache_path)
        if cached.get('checked_at'):
            self._checked_at = cached['checked_at']
            self._catalog_ready(online._compatible_offers(cached['offers'], version.VERSION))
        elif (retry_at := plugin_catalog_retry_at(self.cache_path, cached)) > time.time():
            self._show_rate_limit(retry_at)

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh_timer.start()
        self._schedule_catalog_retry()

    def hideEvent(self, event):
        self._refresh_timer.stop()
        self._retry_timer.stop()
        super().hideEvent(event)

    def open_catalog(self):
        if self.jobs or self.stopping:
            return
        if not self._retry_at and self._checked_at and 0 <= time.time() - self._checked_at < online.CATALOG_CHECK_SECONDS:
            return
        self.refresh_catalog(force=bool(self._retry_at))

    def _schedule_catalog_retry(self):
        if self._retry_at and self.isVisible() and not self.jobs and not self.stopping:
            delay = max(0, math.ceil((self._retry_at - time.time()) * 1000))
            self._retry_timer.start(min(delay, 2_147_483_647))
        else:
            self._retry_timer.stop()

    def _show_rate_limit(self, retry_at):
        self._retry_at = retry_at
        if not self.offers:
            self._catalog_loaded = False
            self.empty.hide()
            self.count.hide()
        retry_time = time.strftime('%H:%M:%S', time.localtime(retry_at))
        prefix = '正在显示缓存目录。' if self.offers else '插件目录加载失败。'
        self.status.setText(f'{prefix} GitHub 接口额度用尽，{retry_time} 后重试。仍可刷新静态目录。')
        self.open_release.setVisible(not self.offers)
        self._schedule_catalog_retry()

    def _busy(self, busy):
        self.refresh.setEnabled(not busy)
        refresh_text = '刷新中…' if self._catalog_refreshing else '刷新插件商店'
        if self.refresh.text() != refresh_text:
            self.refresh.setText(refresh_text)
        self._schedule_catalog_retry()
        reading = any(task.key is None for task in self.jobs)
        running = {task.key: task for task in self.jobs}
        for plugin_id, button in self.buttons.items():
            task = running.get(plugin_id)
            button.setEnabled(bool(button.property('storeEnabled')) and not reading and task is None)
            button.setText(('校验/解压中' if task.percent >= 100 else '下载中…')
                           if task else button.property('storeText'))
            state = self.downloads.states.get(plugin_id)
            progress = self._progress_widgets.get(plugin_id)
            if state and progress:
                progress.set_state(state)
        self.controlsChanged.emit()

    @property
    def jobs(self):
        downloads = getattr(self, 'downloads', None)
        return self._jobs + downloads.jobs if downloads and downloads.jobs else self._jobs

    def set_downloads(self, downloads):
        self.downloads.changed.disconnect(self._download_changed)
        self.downloads.installed.disconnect(self._installed)
        self.downloads.deleteLater()
        self.downloads = downloads
        self._owns_downloads = False
        downloads.changed.connect(self._download_changed)
        downloads.installed.connect(self._installed)
        self._busy(bool(self.jobs))

    def _download_changed(self, plugin_id):
        if self.stopping:
            return
        self._busy(bool(self.jobs))
        self.busyChanged.emit(bool(self.jobs))
        state = self.downloads.states[plugin_id]
        if state['phase'] == 'failed':
            self.status.setText('下载失败：' + state['error'])

    def stop(self):
        if self.stopping:
            return
        self.downloads.changed.disconnect(self._download_changed)
        self.downloads.installed.disconnect(self._installed)
        if self._owns_downloads:
            self.downloads.stop()
        self._retry_timer.stop()
        super().stop()

    def _progress(self, percent):
        if self.stopping:
            return
        task = self.sender()
        task.percent = percent
        self._busy(bool(self.jobs))
        self.status.setText(f'正在并行安装 {len(self.jobs)} 个插件…' if len(self.jobs) > 1
                            else '正在下载、校验和解压插件…')

    def _finish_catalog_refresh(self):
        was_refreshing = self._catalog_refreshing
        self._catalog_refreshing = False
        self._busy(bool(self.jobs))
        return was_refreshing

    def _show_refresh_success(self):
        message = '插件商店已刷新'
        self.status.setText(message)
        QTimer.singleShot(2400, lambda: self.status.clear() if self.status.text() == message else None)

    def refresh_catalog(self, force=False, *, manual=False):
        if self.jobs or self.stopping:
            return
        # The legacy REST deadline does not apply to either signed static endpoint.
        self._retry_at = 0
        self._catalog_refreshing = bool(manual)
        self._busy(True)
        if manual:
            self.status.setText('正在刷新插件商店…')
        if not self._catalog_loaded:
            self.status.setText('正在读取官方插件仓库…')
            self.open_release.hide()
        def read(cancelled, progress):
            with online.session() as client:
                return online.cached_plugin_catalog(client, version.VERSION, self.cache_path, force,
                    include_preview=self.include_preview, cancelled=cancelled)
        self.start(read, self._catalog_ready)

    def _catalog_ready(self, offers):
        manual_refresh = self._finish_catalog_refresh()
        if not self.include_preview:
            offers = [offer for offer in offers if not offer.get('prerelease')]
        if offers != self.offers or not self.buttons:
            self.offers = [dict(offer) for offer in offers]
            self.show_offers(offers)
        cached = online.load_plugin_cache(self.cache_path)
        self._checked_at = 0 if cached.get('retry_at') else cached.get('checked_at', self._checked_at)
        retry_at = plugin_catalog_retry_at(self.cache_path, cached)
        if retry_at > time.time():
            self._show_rate_limit(retry_at)
        else:
            if any(offer.get('cached') for offer in offers):
                self.status.setText('暂时无法刷新，正在显示缓存目录。')
            elif manual_refresh:
                self._show_refresh_success()
            else:
                self.status.clear()
            self.open_release.hide()
        self.offersChanged.emit(self.offers)

    def _failed(self, payload):
        self._finish_catalog_refresh()
        if self.stopping:
            return
        retry_at = plugin_catalog_retry_at(self.cache_path, online.load_plugin_cache(self.cache_path))
        if retry_at > time.time():
            self._show_rate_limit(retry_at)
        else:
            self.status.setText('插件目录加载失败：' + payload[1] + '。')
            self.open_release.setVisible(not self._catalog_loaded)

    def show_offers(self, offers):
        self._catalog_loaded = True
        expanded = [key for key, button in self._detail_buttons.items() if button.isChecked()]
        while self.cards.count():
            self.cards.takeAt(0)
        for card in self._offer_cards.values():
            card.deleteLater()
        self.buttons = {}
        self._progress_widgets = {}
        self._offer_cards = {}
        self._detail_buttons = {}
        self._details = {}
        self._display_offers = [dict(offer) for offer in offers]
        installed = {entry['id']: entry for entry in self.manager.catalog()} if self.manager else {}
        self._installed_ids = set(installed)
        pending = plugin_updates.pending_versions(self.manager) if self.manager else {}
        self._update_ids = {offer['id'] for offer in available_plugin_updates(installed, pending, offers)}
        for offer in offers:
            card = SettingsSurface()
            card.setObjectName('PluginCard')
            card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
            body = QVBoxLayout(card)
            body.setSizeConstraint(QLayout.SetMinimumSize)
            body.setAlignment(Qt.AlignTop)
            body.setContentsMargins(14, 10, 14, 10)
            body.setSpacing(12)
            summary = QVBoxLayout()
            summary.setSpacing(4)
            header = QHBoxLayout()
            header.setSpacing(10)
            header.addWidget(PluginStoreLogo(offer, card), 0, Qt.AlignTop)
            header.addLayout(summary, 1)
            body.addLayout(header)
            title = ElidedLabel(offer['name'] + ('  v' + offer['version'] if offer['version'] else '')
                                + (' · Preview' if offer.get('prerelease') else ''))
            title.setObjectName('PluginName')
            title.setTextFormat(Qt.PlainText)
            title.setToolTip(offer['name'])
            summary.addWidget(title)
            button = PluginActionButton('安装')
            button.setMinimumWidth(button.fontMetrics().horizontalAdvance('校验/解压中') + 28)
            description = ElidedLabel(' '.join(str(offer.get('description') or '暂无说明').split()), card)
            description.setObjectName('SettingsHint')
            description.setTextFormat(Qt.PlainText)
            description.setToolTip(offer.get('description') or '暂无说明')
            note = offer.get('reason', '')
            allowed = offer.get('available', False) and self.manager is not None
            existing = installed.get(offer['id'])
            if existing and existing.get('pending_removal'):
                button.setText('待重启卸载')
                note = existing['reason']
                allowed = False
            elif offer['id'] in pending:
                button.setText('待重启')
                note = '新版本已下载'
                allowed = False
            elif existing:
                try:
                    newer = bool(offer['version']) and plugin_version_key(offer['version']) > plugin_version_key(existing['version'])
                except ValueError:
                    newer = False
                button.setText('更新' if newer else '已安装')
                note = f"当前版本：{existing['version']}" + (' · ' + note if note else '')
                allowed = allowed and newer
            elif not offer.get('available'):
                button.setText('暂不可安装')
            button.setProperty('storeText', button.text())
            button.setProperty('storeEnabled', allowed)
            button.setEnabled(allowed and not self.jobs)
            button.clicked.connect(lambda _checked=False, entry=offer: self.install_offer(entry))
            self.buttons[offer['id']] = button
            summary.addWidget(description)
            hint = ElidedLabel(note or ' ', card)
            hint.setObjectName('SettingsHint')
            hint.setTextFormat(Qt.PlainText)
            hint.setToolTip(note)
            footer = QHBoxLayout()
            details = DisclosureButton(card)
            details.setText('详情')
            details.setObjectName('PluginDetailsButton')
            details.setAccessibleName('查看 ' + offer['name'] + ' 的详情')
            details.toggled.connect(lambda checked, entry=offer: self._toggle_details(entry, checked))
            self._detail_buttons[offer['id']] = details
            footer.addWidget(hint, 1)
            author = str(offer.get('author') or '').strip().lstrip('@')
            if author:
                credit = ElidedLabel('@' + author, card)
                credit.setObjectName('PluginAuthor')
                credit.setTextFormat(Qt.PlainText)
                credit.setToolTip('@' + author)
                credit.setAccessibleName('GitHub 作者：' + author)
                credit.setStyleSheet(f'color: {theme.TEXT3}; font-size: {theme.FONT_CAPTION}px;')
                footer.addWidget(credit, 0, Qt.AlignRight | Qt.AlignBottom)
            summary.addLayout(footer)
            from .update_progress_ui import UpdateProgress
            progress = UpdateProgress(card, button=button)
            self._progress_widgets[offer['id']] = progress
            actions = QHBoxLayout()
            actions.setSpacing(8)
            actions.addWidget(progress, 1)
            actions.addWidget(details)
            body.addLayout(actions)
            self._offer_cards[offer['id']] = card
            self.cards.addWidget(card)
        self._filter_offers()
        self.update_dots()
        for key in expanded:
            if key in self._detail_buttons:
                self._detail_buttons[key].setChecked(True)

    def _filter_offers(self, *_args, reset_scroll=True):
        query = self.search.text()
        scope = self.filter.currentIndex()
        visible = []
        for offer in self._display_offers:
            plugin_id = offer['id']
            text = ' '.join(str(offer.get(key) or '') for key in ('name', 'id', 'description', 'author')).casefold()
            matches = matches_query(text, query)
            matches = matches and (scope == 0 or (scope == 1 and plugin_id not in self._installed_ids)
                or (scope == 2 and plugin_id in self._installed_ids)
                or (scope == 3 and plugin_id in self._update_ids))
            self._offer_cards[plugin_id].setVisible(matches)
            if matches:
                visible.append(offer)
        if self.sort.currentIndex() == 1:
            visible.sort(key=lambda offer: (offer['name'].casefold(), offer['id']))
        elif self.sort.currentIndex() == 2:
            visible.sort(key=lambda offer: (offer['id'] not in self._update_ids, offer['name'].casefold(), offer['id']))
        position = self.scroll.verticalScrollBar().value()
        while self.cards.count():
            self.cards.takeAt(0)
        for offer in visible:
            self.cards.addWidget(self._offer_cards[offer['id']])
        self.cards.fit_columns(self.scroll.viewport().width() - 4)
        self.count.setText(f'{len(visible)} / {len(self._display_offers)} 个插件')
        self.count.setVisible(self._catalog_loaded)
        self.empty.setText('没有符合条件的插件，请尝试其他关键词或筛选条件。'
                           if self._display_offers else '插件目录暂无可显示的插件。')
        self.empty.setVisible(self._catalog_loaded and not visible)
        self.scroll.verticalScrollBar().setValue(0 if reset_scroll else position)

    def eventFilter(self, watched, event):
        if watched is self.scroll.viewport() and event.type() == QEvent.Resize:
            if event.size().width() != event.oldSize().width():
                self._filter_offers(reset_scroll=False)
        return super().eventFilter(watched, event)

    def show_details(self, offer):
        self._detail_buttons[offer['id']].setChecked(True)
        return self._details[offer['id']]

    def _toggle_details(self, offer, expanded):
        key = offer['id']
        button = self._detail_buttons[key]
        button.setText('收起' if expanded else '详情')
        if expanded and key not in self._details:
            card = self._offer_cards[key]
            panel = PluginDetailsPanel(self, offer, parent=card)
            panel.collapsed.connect(lambda: button.setChecked(False))
            card.layout().insertWidget(1, panel)
            self._details[key] = panel
        panel = self._details.get(key)
        if panel is not None:
            if expanded:
                panel.refresh_action()
            panel.setVisible(expanded)
            panel.updateGeometry()

    def update_dots(self):
        unread = {offer['id'] for offer in self.offers
                  if offer['id'] in self._update_ids and self.seen_versions.get(offer['id']) != offer['version']}
        for plugin_id, button in self.buttons.items():
            set_update_dot(button, plugin_id in unread)
        self._busy(bool(self.jobs))

    def install_offer(self, offer):
        if (not self.manager or not offer.get('available') or self.stopping
                or any(task.key in (None, offer['id']) for task in self.jobs)):
            return
        button = self.buttons.get(offer['id'])
        if button is not None and button.hasFocus():
            button.clearFocus()  # Disabling a focused button otherwise scrolls to the next card.
        self.status.setText('正在下载安装包…')
        self.downloads.start(offer)

    def _installed(self, result):
        from .online_ui import show_result
        plugin_id, new = result
        self._installed_ids.add(plugin_id)
        self._update_ids.discard(plugin_id)
        self.installed.emit(plugin_id)
        button = self.buttons.get(plugin_id)
        if button is not None:
            button.setProperty('storeText', '已安装' if new else '待重启')
            button.setProperty('storeEnabled', False)
        self.update_dots()  # Keep the cards and their scroll position while changing the completed action.
        self._filter_offers(reset_scroll=False)
        self.offersChanged.emit(self.offers)
        self.status.clear()
        show_result(self.window(), '插件已安装')
