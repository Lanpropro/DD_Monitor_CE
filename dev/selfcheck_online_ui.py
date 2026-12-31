"""商店实际下载安装/升级、后台任务关闭、版本页和录制退出接入。"""
from contextlib import nullcontext
import json
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest.mock import patch
import zipfile

os.environ['DDM_NO_SAVE'] = '1'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtTest import QTest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QTimer, Qt
from PySide6.QtWidgets import QApplication, QFrame, QLabel
from ddm import app as app_module, config, online, theme, update_install
from ddm.dialogs import PluginRemovePrompt, SettingsDialog
from ddm.online_ui import OnlinePage, PluginStorePage
from ddm.version import VERSION, VERSION_TAG
from ddm.plugins import PluginManager, read_manifest
from ddm.settings_plugins import PluginSettingsPage
from ddm.ui import LoadingPlaceholder


def check_plugin_segments(app):
    from ddm.plugin_action_ui import PluginNavigation
    from ddm.settings_search import reveal_setting
    with patch.object(PluginStorePage, 'open_catalog'):
        page = PluginSettingsPage()
        assert page.empty.text() == '暂无已安装插件。'
        page.resize(620, 440)
        page.setAttribute(Qt.WA_ShowWithoutActivating)
        page.move(-10000, -10000)
        page.show()
        try:
            assert isinstance(page.segments, PluginNavigation)
            for mode in ('dark', 'light'):
                theme.apply(mode)
                app.setStyleSheet(theme.qss())
                page.tabs.setCurrentIndex(0)
                app.processEvents()
                left, right = page.segments.buttons.values()
                assert left.isChecked() and not right.isChecked()
                assert page.install_button.y() <= left.geometry().center().y() <= page.install_button.geometry().bottom()
                assert right.geometry().right() < page.segments.hint.x() < page.install_button.x()
                assert left.geometry().contains(round(page.segments.indicator().center().x()), left.geometry().center().y())
                assert page.segments.indicator().bottom() == page.segments.height()
                page.setProperty('settings_segment_motion', mode == 'dark')
                QTest.mouseClick(right, Qt.LeftButton)
                if page.segments.motion.enabled():
                    assert page.segments.motion._timer.isActive()
                else:
                    assert not page.segments.motion._timer.isActive()
                    assert right.geometry().contains(round(page.segments.indicator().center().x()), right.geometry().center().y())
                assert page.tabs.currentWidget() is page.store_page
                QTest.keyClick(right, Qt.Key_Left)
                assert page.tabs.currentIndex() == 0
                if mode == 'dark':
                    with patch('ddm.motion.enabled', return_value=True):
                        start = page.segments.indicator().left()
                        target = left.mapFromGlobal(right.mapToGlobal(right.rect().center()))
                        QTest.mousePress(left, Qt.LeftButton)
                        QTest.mouseMove(left, target)
                        assert page.segments.indicator().left() > start
                        assert page.tabs.currentIndex() == 0
                        QTest.mouseRelease(left, Qt.LeftButton, pos=target)
                        assert page.tabs.currentWidget() is page.store_page
                        assert page.segments.motion._timer.isActive()
                        page.tabs.setCurrentIndex(0)
                reveal_setting(page, '插件商店', '刷新插件商店')
                assert right.isChecked() and page.store_page.isVisible()
                assert right.geometry().contains(round(page.segments.indicator().center().x()), right.geometry().center().y())
                page.resize(410, 480)
                QTest.qWait(50)
                browser = page.store_page.browser
                assert page.width() == 410 and browser.filter.y() > browser.search.y()
                assert page.segments.rect().contains(page.install_button.geometry())
                assert page.segments.hint.width() >= page.segments.hint.sizeHint().width()
                assert browser.sort.geometry().right() < browser.width()
                page.resize(860, 480)
                QTest.qWait(50)
                assert browser.filter.x() > browser.search.geometry().right()
        finally:
            page.store_page.stop()
            page.close()
            theme.apply('dark')
            app.setStyleSheet(theme.qss())


def check_refresh_feedback(app, root):
    release = threading.Event()

    def catalog(*args, **kwargs):
        assert release.wait(5)
        return [dict(id='sample', name='示例插件', version='1.0', description='示例', available=True)]

    with patch.object(config, 'data_root', return_value=str(root)),             patch.object(online, 'session', return_value=nullcontext(None)),             patch.object(online, 'cached_plugin_catalog', side_effect=catalog) as fetch:
        store = PluginStorePage(None)
        button = store.refresh
        store.setAttribute(Qt.WA_ShowWithoutActivating)
        store.move(-10000, -10000)
        store.resize(720, 460)
        original_size = theme.FONT_CONTROL
        store.show()
        try:
            app.processEvents()
            normal = store.search.geometry(), button.geometry()
            QTest.mouseClick(button, Qt.LeftButton)
            QTest.mouseClick(button, Qt.LeftButton)
            assert button.text() == '刷新中…' and not button.isEnabled()
            assert isinstance(store.loading, LoadingPlaceholder)
            assert store.loading.isVisible() and not store.scroll.isVisible()
            before = button.grab().toImage()
            QTest.qWait(140)
            assert before != button.grab().toImage()
            assert (store.search.geometry(), button.geometry()) == normal
            release.set()
            settle(app, store)
            assert fetch.call_count == 1
            assert button.text() == '刷新插件商店' and button.isEnabled()
            assert not store.loading.isVisible() and store.scroll.isVisible()
            cached_button = store.buttons['sample']
            assert cached_button.isVisible()
            assert (store.search.geometry(), button.geometry()) == normal
            assert store.status.text() == '插件商店已刷新'
            assert not button.is_refreshing()

            theme.configure_appearance({'appearance_font_size': 18})
            app.setStyleSheet(theme.qss())
            app.processEvents()
            assert button.width() >= button.sizeHint().width()
            wide = store.search.geometry(), button.geometry()
            assert wide[1].width() > normal[1].width()

            # The first deadline must not clear the second confirmation.
            QTest.qWait(1500)
            release.clear()
            QTest.mouseClick(button, Qt.LeftButton)
            assert not store.loading.isVisible() and store.scroll.isVisible() and cached_button.isVisible()
            release.set()
            settle(app, store)
            QTest.qWait(1200)
            assert store.status.text() == '插件商店已刷新'
            QTest.qWait(1500)
            assert not store.status.text()

            fetch.side_effect = ValueError('offline')
            QTest.mouseClick(button, Qt.LeftButton)
            settle(app, store)
            assert button.isEnabled() and '加载失败' in store.status.text()
            assert not store.loading.isVisible() and store.scroll.isVisible() and cached_button.isVisible()
            assert not button.is_refreshing() and not store._success_timer.isActive()
            assert (store.search.geometry(), button.geometry()) == wide
            fetch.side_effect = catalog
            QTest.mouseClick(button, Qt.LeftButton)
            settle(app, store)
            assert store._success_timer.isActive()
        finally:
            release.set()
            store.stop()
            store.close()
            assert not store._success_timer.isActive()
            store.deleteLater()
            theme.configure_appearance({'appearance_font_size': original_size})
            app.setStyleSheet(theme.qss())

        store = PluginStorePage(None)
        store.setAttribute(Qt.WA_ShowWithoutActivating)
        store.move(-10000, -10000)
        store.show()
        try:
            fetch.side_effect = ValueError('offline')
            store.open_catalog()
            settle(app, store)
            assert '加载失败' in store.status.text() and not store.loading.isVisible()
            fetch.side_effect = catalog
            release.clear()
            store.refresh.click()
            assert store.loading.isVisible()
            store.stop()
            assert not store.loading.isVisible()
        finally:
            release.set()
            store.stop()
            store.close()
            store.deleteLater()


def check_store_card_interruptions(app, root):
    from types import SimpleNamespace

    def wait_until(ready):
        deadline = time.monotonic() + 8
        while not ready() and time.monotonic() < deadline:
            app.processEvents()
        assert ready()

    installed = []
    manager = SimpleNamespace(catalog=lambda: installed, plugins_dir=str(root))
    offers = [dict(id=f'card_{i}', name=f'插件 {i}', version='1.0', available=True) for i in range(6)]
    with patch.object(config, 'data_root', return_value=str(root)), patch('ddm.online_ui.show_result'):
        store = PluginStorePage(manager, defer_cards=True)
        store.setAttribute(Qt.WA_ShowWithoutActivating)
        store.move(-10000, -10000)
        try:
            store._catalog_ready(offers)
            store.show()
            wait_until(lambda: store.buttons)
            assert store.loading.isVisible()
            store.hide()
            installed.append(offers[-1])
            store._installed(('card_5', True))
            store.show()
            wait_until(lambda: not store.loading.isVisible())
            assert store.buttons['card_5'].text() == '已安装' and not store.buttons['card_5'].isEnabled()
        finally:
            store.stop()
            store.close()
            store.deleteLater()

        store = PluginStorePage(manager, defer_cards=True)
        store.setAttribute(Qt.WA_ShowWithoutActivating)
        store.move(-10000, -10000)
        try:
            store._catalog_ready(offers)
            store.show()
            wait_until(lambda: store.buttons)
            replacement = [dict(item, id='new_' + item['id']) for item in offers]
            store._catalog_ready(replacement)
            assert not store.buttons
            with patch.object(store, '_add_cards', side_effect=ValueError('invalid card')) as build:
                wait_until(lambda: not store.loading.isVisible())
                build.assert_called_once()
            assert '加载失败' in store.status.text() and not store.buttons and store.refresh.isEnabled()
            store._catalog_ready(replacement)
            wait_until(lambda: not store.loading.isVisible())
            assert set(store.buttons) == {item['id'] for item in replacement}
        finally:
            store.stop()
            store.close()
            store.deleteLater()


def check_catalog_rate_limit(app, root):
    from selfcheck_plugin_cache import Client, Response, published

    limited = Response(status_code=429)
    limited.headers = {'Retry-After': '90'}
    client = Client([limited, published([])])
    with patch.object(config, 'data_root', return_value=str(root)), \
            patch('ddm.signed_plugin_catalog.fetch', return_value=None), \
            patch.object(online, 'session', return_value=nullcontext(client)), \
            patch('time.time', return_value=1_000) as clock, \
            patch('ddm.plugin_store_ui.QDesktopServices.openUrl') as open_url:
        store = PluginStorePage(None)
        store.setAttribute(Qt.WA_ShowWithoutActivating)
        store.move(-10000, -10000)
        store.show()
        try:
            store.open_catalog()
            settle(app, store)
            assert '插件目录加载失败' in store.status.text() and 'GitHub' in store.status.text()
            assert not store.loading.isVisible()
            assert store.empty.isHidden() and store.count.isHidden()
            assert store.open_release.isVisible() and store.refresh.isEnabled()
            store.open_release.click()
            assert open_url.call_args.args[0].toString() == f'https://github.com/{online.PLUGIN_REPOSITORY}/releases'
            with patch('ddm.signed_plugin_catalog.fetch', return_value=None) as static:
                store.refresh.click()
                settle(app, store)
                static.assert_called_once()
            assert len(client.calls) == 1 and store._retry_timer.isActive()
            assert not store.loading.isVisible()
            clock.return_value = 1_090
            store._schedule_catalog_retry()
            QTest.qWait(30)
            settle(app, store)
            assert len(client.calls) == 2
            assert store.refresh.isEnabled() and store.open_release.isHidden()
            assert store.status.text() == '插件商店已刷新' and store.empty.isVisible()
            assert not store.loading.isVisible() and store.scroll.isVisible()
        finally:
            store.stop()
            store.close()


def check_store_scroll(app, root):
    from types import SimpleNamespace
    plugins = {'bili_live': ('B站直播互动', '文字与表情'),
               'domestic_live': ('国内直播平台', '国内平台'),
               'global_live': ('海外直播平台', '海外平台'),
               'match_sync': ('比赛二路同步', '比赛画面对齐')}
    entries = [dict(id=key, name=name, description=description, version='1.0', enabled=True,
                    status='已加载', reason='') for key, (name, description) in plugins.items()]
    manager = SimpleNamespace(catalog=lambda *, include_icons=True: [dict(entry) for entry in entries], enabled=None,
                              plugins_dir=str(root / 'scroll-plugins'), _removed=set())
    offers = [dict(entry, version='1.1', available=True, notes='\n'.join(['更新说明，保留阅读位置'] * 18))
              for entry in entries]
    offers.extend(dict(id=f'scroll_{index}', name=f'浏览测试 {index}', description='紧凑插件说明',
                       version='1.0', available=True) for index in range(24))
    with patch.object(PluginStorePage, 'open_catalog'):
        dialog = SettingsDialog({}, {}, plugin_manager=manager)
        dialog.nav.setCurrentRow(SettingsDialog.PAGE_INDEX['plugins'])
        dialog.plugin_page.tabs.setCurrentIndex(1)
        store = dialog.plugin_page.store_page
        store.offers = offers
        store.show_offers(offers)
        dialog.show()
        app.processEvents()
        scroll = store.scroll
        bar = scroll.verticalScrollBar()
        button = store.buttons[offers[1]['id']]
        button.setFocus()
        app.processEvents()
        scroll.ensureWidgetVisible(button)
        app.processEvents()
        assert bar.maximum() > 500
        task = SimpleNamespace(key=offers[1]['id'], percent=0)
        def start(offer):
            store.jobs.append(task)
            store.busyChanged.emit(True)
        try:
            with patch.object(store.downloads, 'start', start), patch('ddm.online_ui.show_result') as show_result:
                QTest.mousePress(button, Qt.LeftButton)
                app.processEvents()
                before = bar.value()
                QTest.mouseRelease(button, Qt.LeftButton)
                app.processEvents()
                assert bar.value() == before, ('Download start moved scroll', before, bar.value(), button.hasFocus(), app.focusWidget())
                bar.setValue(min(bar.maximum(), before + 40))  # Reading another card during download remains possible.
                before = bar.value()
                with patch.object(store, 'sender', return_value=task):
                    store._progress(50)
                app.processEvents()
                assert bar.value() == before, 'Download progress moved scroll'
                store.jobs.clear()
                store.busyChanged.emit(False)
                store._installed((offers[1]['id'], False))
                app.processEvents()
                assert bar.value() == before, 'Install completion moved scroll'
                assert not store.status.text()
                show_result.assert_called_once_with(dialog, '插件已安装')
            page = dialog.plugin_page
            plugin_id = entries[0]['id']
            card = page.cards.itemAt(0).widget()
            with patch.object(manager, 'remove_plugin', create=True) as remove:
                def cancel(prompt):
                    text = '\n'.join(label.text() for label in prompt.findChildren(QLabel))
                    assert entries[0]['name'] in text and plugin_id not in text
                    return PluginRemovePrompt.Rejected
                with patch.object(PluginRemovePrompt, 'exec', cancel):
                    page._remove(plugin_id, card)
                remove.assert_not_called()
                assert plugin_id in page.checks
                with patch.object(PluginRemovePrompt, 'exec', return_value=PluginRemovePrompt.Accepted):
                    page._remove(plugin_id, card)
                remove.assert_called_once_with(plugin_id)
                assert plugin_id not in page.checks
        finally:
            store.jobs.clear()
            dialog.close()
            dialog.deleteLater()
            app.processEvents()


def check_plugin_card_actions(app, root):
    from types import SimpleNamespace
    from PySide6.QtWidgets import QPushButton
    from ddm.plugin_store_ui import PluginStoreLogo

    entry = dict(id='fixture', name='测试插件', description='', version='1.0', enabled=True,
                 status='已加载', reason='')
    context = SimpleNamespace(name='fixture', platform=lambda kind: SimpleNamespace(
        label='播放测试', playback_account=True))
    manager = SimpleNamespace(catalog=lambda: [entry], enabled=None, plugins_dir=str(root / 'actions'),
                              plugins=[SimpleNamespace(context=context)], _platform_owner={'test': 'fixture'},
                              window=SimpleNamespace(open_login=lambda: None), _removed=set())
    with patch.object(PluginStorePage, 'open_catalog'):
        page = PluginSettingsPage(manager)
        store = page.store_page
        store.offers = [dict(entry, version='2.0', available=True)]
        store.show_offers(store.offers)
        store.offersChanged.emit(store.offers)
        page.resize(410, 560)
        page.show()
        app.processEvents()
        card = page._installed_cards['fixture']
        assert page.installed_scroll.horizontalScrollBar().maximum() == 0
        buttons = {b.text(): b for b in card.findChildren(QPushButton)}
        for label in ('更新', '播放测试账号设置', '删除'):
            assert buttons[label].isVisible() and not buttons[label].icon().isNull()
        generic = card.findChild(PluginStoreLogo).grab().toImage()
        cut = PluginStoreLogo({'id': 'ddcut_replay'}, page).grab().toImage()
        later = PluginStoreLogo({'name': 'B站稍后再看'}, page).grab().toImage()
        assert cut != later and generic not in (cut, later)
        store.stop()
        page.close()
        page.deleteLater()


def check_store_browser(app, root):
    from types import SimpleNamespace
    from ddm.plugin_store_ui import PluginStoreLogo
    from selfcheck_plugin_cache import CATALOG_LOGO
    offers = [dict(id=f'browser_{index:03d}', name=f'插件 {63-index:02d}', version='1.1',
                   description='直播辅助 ' + ('录制工具' if index % 2 else '弹幕工具') + ' 长说明' * 30,
                   author='Alice' if index % 2 else 'Bob', available=True,
                   notes='\n'.join(f'完整更新说明 {line}' for line in range(60))) for index in range(64)]
    entries = [dict(offer, version='1.0', enabled=True, status='已加载', reason='') for offer in offers[:3]]
    offers[1]['version'] = '1.0'
    offers[2].update(available=False, reason='需要新版主程序')
    offers[0]['icon_png'] = CATALOG_LOGO
    offers[1]['icon_png'] = 'invalid data'
    offers[62].update(name='插件 99 ' + '很长的插件名称' * 30, author='Bob' * 60)
    manager = SimpleNamespace(catalog=lambda: entries, enabled=None,
                              plugins_dir=str(root / 'browser-plugins'), _removed=set())
    for mode in ('dark', 'light'):
        theme.apply(mode)
        with patch.object(PluginStorePage, 'open_catalog'):
            page = PluginStorePage(manager)
            page.show_offers(offers)
            page.resize(540, 560)
            page.show()
            app.processEvents()
            assert page.count.text() == '64 / 64 个插件'
            logo = page._offer_cards['browser_000'].findChild(PluginStoreLogo, 'PluginStoreLogo')
            generic = page._offer_cards['browser_001'].findChild(PluginStoreLogo, 'PluginStoreLogo')
            assert logo.pixmap.width() == 40 and logo.pixmap.height() == 20
            assert generic.pixmap.isNull() and logo.size() == generic.size()
            update, installed, install = (page.buttons[f'browser_{i:03d}'] for i in (0, 1, 3))
            assert not any(b.icon().isNull() for b in (page.refresh, page.open_release, update, installed, install))
            assert not installed.isEnabled() and installed.text() == '已安装'
            upgrade, done, original = (b.icon().pixmap(16, 16).toImage() for b in (update, installed, install))
            assert upgrade != done and original not in (upgrade, done)
            page.downloads.states['browser_003'] = {'phase': 'failed', 'error': 'offline'}
            page._busy(False)
            assert install.text() == '重试' and install.icon().pixmap(16, 16).toImage() != original
            page.downloads.states.pop('browser_003')
            page._busy(False)
            assert install.text() == '安装' and install.icon().pixmap(16, 16).toImage() == original
            image = logo.grab().toImage()
            assert image.pixelColor(image.width() // 2, image.height() // 2).red() == 230
            assert page.scroll.horizontalScrollBar().maximum() == 0
            assert all(card.height() >= card.minimumSizeHint().height() for card in page._offer_cards.values()), \
                'Plugin cards must reserve the complete text and action-row height'
            page.resize(400, 560)
            app.processEvents()
            assert page.scroll.horizontalScrollBar().maximum() == 0, 'Long titles/authors must not widen the plugin list'
            page.resize(540, 560)
            app.processEvents()
            position = page.search.mapTo(page, QPoint()).y()
            page.scroll.verticalScrollBar().setValue(400)
            app.processEvents()
            assert page.search.mapTo(page, QPoint()).y() == position, 'Search must remain above the scrolling list'
            page.search.setText('ALICE 录制')
            assert page.count.text() == '32 / 64 个插件'
            page.search.clear()
            page.filter.setCurrentIndex(3)
            assert page.count.text() == '1 / 64 个插件'
            assert page.cards.itemAt(0).widget() is page._offer_cards['browser_000']
            page.filter.setCurrentIndex(2)
            assert page.count.text() == '3 / 64 个插件'
            page.filter.setCurrentIndex(1)
            assert page.count.text() == '61 / 64 个插件'
            page.filter.setCurrentIndex(0)
            page.sort.setCurrentIndex(1)
            assert page.cards.itemAt(0).widget() is page._offer_cards['browser_063']
            page.sort.setCurrentIndex(2)
            assert page.cards.itemAt(0).widget() is page._offer_cards['browser_000']
            button = page.buttons['browser_000']
            details = page.show_details(offers[0])
            app.processEvents()
            assert '完整更新说明 59' in details.document.text()
            with patch.object(page, 'install_offer') as install:
                page.buttons['browser_000'].click()
                install.assert_called_once_with(offers[0])
            page.jobs.append(SimpleNamespace(key='browser_000', percent=35))
            page._busy(True)
            assert not page.buttons['browser_000'].isEnabled() and page.buttons['browser_000'].text() == '下载中…'
            page.search.setText('没有这样的插件')
            assert page.empty.isVisible() and page.count.text() == '0 / 64 个插件'
            assert page.buttons['browser_000'] is button, 'Filtering must retain the active installation control'
            page.search.clear()
            page.jobs.clear()
            page._busy(False)
            page.show_offers([dict(offers[0], version='1.2')])
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            from shiboken6 import isValid
            assert not isValid(details), 'Rebuilding a card must retire its owned details'
            details = page._details['browser_000']
            assert details.offer['version'] == '1.2' and not details.isWindow()
            details.close()
            page.show_offers(offers[:1])
            app.processEvents()
            assert page.count.text() == '1 / 1 个插件'
            page._catalog_ready([dict(offers[0], cached=True)])
            assert page.status.text() == '暂时无法刷新，正在显示缓存目录。'
            page.close()
            page.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    theme.apply('dark')
    print('PASS: compact catalog, fixed search, status filters, ordering, full details and active-download identity')


def check_plugin_page_boundaries(app, root):
    from types import SimpleNamespace
    entries = [dict(id=f'boundary_{index}', name=f'插件 {index}', version='1.0',
                    description='很长的插件说明 ' * 20, enabled=True, status='已加载', reason='')
               for index in range(12)]
    manager = SimpleNamespace(catalog=lambda *, include_icons=True: entries, enabled=None,
                              plugins_dir=str(root / 'boundary-plugins'), _removed=set())
    with patch.object(PluginStorePage, 'open_catalog'):
        dialog = SettingsDialog({}, {}, plugin_manager=manager)
        dialog.nav.setCurrentRow(SettingsDialog.PAGE_INDEX['plugins'])
        plugins = dialog.plugin_page
        header = plugins.layout().itemAt(0).layout().itemAt(0).layout()
        assert header.count() == 1 and header.itemAt(0).widget().text() == '插件'
        assert plugins.install_button.toolTip() == '支持 ZIP 插件包及内含插件 ZIP 的 EXE，可拖入此页安装。'
        page = plugins.store_page
        page.offers = [dict(entry, available=True) for entry in entries]
        page.offers[1]['author'] = 'Example'
        page.show_offers(page.offers)
        page.offersChanged.emit(page.offers)
        dialog.resize(1200, 800)
        dialog.plugin_page.tabs.setCurrentIndex(1)
        dialog.show()
        QTest.qWait(180)
        def bounds(widget):
            return widget.rect().translated(dialog.mapFromGlobal(widget.mapToGlobal(QPoint())))
        rows = []
        for index, browser, cards in ((0, plugins.installed_browser, plugins._installed_cards),
                                      (1, page.browser, page._offer_cards)):
            plugins.tabs.setCurrentIndex(index)
            QTest.qWait(80)
            assert abs(bounds(browser.search).center().y() - bounds(browser.filter).center().y()) <= 1
            assert bounds(browser.search).right() < bounds(browser.filter).left()
            assert bounds(browser.filter).right() < bounds(browser.sort).left()
            first, second = cards['boundary_0'], cards['boundary_1']
            assert first.findChild(QLabel, 'PluginAuthor').text() == 'DD 监控室 CE 官方'
            assert second.findChild(QLabel, 'PluginAuthor').text() == '@Example'
            assert first.height() == second.height() and first.y() == second.y()
            rows.append((bounds(first).top(), first.height()))
        assert rows[0] == rows[1], rows
        assert bounds(page).contains(bounds(page.refresh)), 'Refresh must stay inside the store toolbar, clear of the tab edge'
        assert not bounds(page.search).intersects(bounds(page.refresh)), 'Search and refresh must not overlap'
        assert bounds(page.search).top() > bounds(plugins.segments).bottom()
        assert bounds(page.scroll).bottom() <= dialog.height() - 8, 'List must remain inside the settings shell'
        assert dialog.height() - bounds(page.scroll).bottom() < 45, 'List should use the removed footer space'
        page.scroll.verticalScrollBar().setValue(page.scroll.verticalScrollBar().maximum())
        app.processEvents()
        assert bounds(page.cards.itemAt(page.cards.count()-1).widget()).bottom() <= bounds(page.scroll.viewport()).bottom() - 8
        dialog.close()
        dialog.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    print('PASS: plugin toolbar and list fit the shell without a save footer')


def check_installed_browser(app, root):
    from base64 import b64decode
    from types import SimpleNamespace
    from ddm.plugin_store_ui import PluginStoreLogo
    from selfcheck_plugin_cache import CATALOG_LOGO, package

    archive = root / 'installed-logo.zip'
    archive.write_bytes(package('installed_00', icon='icon.png',
                                files={'icon.png': b64decode(CATALOG_LOGO)}))
    installer = PluginManager(plugins_dir=str(root / 'installed-logo'))
    assert installer.install_zip(str(archive)) == 'installed_00'
    icon = installer.catalog()[0]['icon_png']
    assert icon == CATALOG_LOGO
    entries = [dict(id=f'installed_{index:02d}', name=f'插件 {15-index:02d}', version='1.0',
                    description='完整说明 ' * 60, enabled=index % 2 == 0,
                    status='已加载' if index % 2 == 0 else '未启用', reason='') for index in range(16)]
    entries[0].update(name='长名称' * 60, status='加载失败', reason='完整失败原因 ' * 80, icon_png=icon)
    offers = [dict(entry, version='1.1', author='Alice' if index % 2 else 'Bob' * 60,
                   available=True, notes='完整更新记录末尾') for index, entry in enumerate(entries[:3])]
    offers.extend(dict(id=f'extra_{index:02d}', name=f'商店插件 {index:02d}', version='1.0',
                       description='未安装', available=True) for index in range(3, 16))
    manager = SimpleNamespace(catalog=lambda *, include_icons=True: [dict(entry) for entry in entries], enabled=None,
                              plugins_dir=str(root / 'installed-browser'), _removed=set())
    for mode in ('dark', 'light'):
        theme.apply(mode)
        app.setStyleSheet(theme.qss())
        with patch.object(PluginStorePage, 'open_catalog'):
            dialog = SettingsDialog({}, {}, plugin_manager=manager)
            dialog.nav.setCurrentRow(SettingsDialog.PAGE_INDEX['plugins'])
            page = dialog.plugin_page
            store = page.store_page
            store._catalog_ready(offers[:1])
            details = page._show_installed_details('installed_00')
            offers[0] = dict(offers[0], notes='更新后的完整更新记录末尾')
            store._catalog_ready(offers)
            assert '更新后的完整更新记录末尾' in details.document.text()
            page._detail_buttons['installed_00'].setChecked(False)
            assert not store._offer_cards, 'Installed tab must not build hidden store cards'
            assert set(page.checks) == {entry['id'] for entry in entries}
            assert set(page.enabled_plugins()) == {entry['id'] for entry in entries if entry['enabled']}
            assert not page.update_buttons['installed_02'].isHidden(), 'Use latest metadata before opening store'
            browser = page.installed_browser
            dialog.show()
            app.processEvents()
            assert not store._offer_cards
            page.tabs.setCurrentIndex(1)
            assert store.loading.isVisible() and not store.scroll.isVisible()
            deadline = time.monotonic() + 8
            while not store.buttons and time.monotonic() < deadline:
                app.processEvents()
            partial = set(store.buttons)
            assert 0 < len(partial) < len(offers) and not store.scroll.isVisible()
            page.tabs.setCurrentIndex(0)
            app.processEvents()
            assert not store.loading.isVisible() and set(store.buttons) == partial
            page.tabs.setCurrentIndex(1)
            assert store.loading.isVisible() and not store.scroll.isVisible()
            store.search.setText('extra_15')
            while store.loading.isVisible() and time.monotonic() < deadline:
                assert not store.scroll.isVisible(), 'Do not expose a partly built catalog'
                app.processEvents()
            assert not store.loading.isVisible() and store.scroll.isVisible()
            assert set(store.buttons) == {entry['id'] for entry in offers}
            assert store.count.text() == '1 / 16 个插件' and store.buttons['extra_15'].isVisible()
            store.search.clear()
            assert store.count.text() == '16 / 16 个插件'
            first = store._offer_cards['installed_00']
            page.tabs.setCurrentIndex(0)
            page.tabs.setCurrentIndex(1)
            assert not store.loading.isVisible() and store.scroll.isVisible()
            assert store._offer_cards['installed_00'] is first
            page.tabs.setCurrentIndex(0)
            assert browser.count.text() == '16 / 16 个插件'
            logo = page._installed_cards['installed_00'].findChild(PluginStoreLogo)
            generic = page._installed_cards['installed_01'].findChild(PluginStoreLogo)
            assert (logo.pixmap.width(), logo.pixmap.height()) == (40, 20)
            assert generic.pixmap.isNull()
            assert not page.install_button.icon().isNull()
            assert not page.update_buttons['installed_00'].icon().isNull()
            image = logo.grab().toImage()
            assert image.pixelColor(image.width() // 2, image.height() // 2).red() == 230
            assert page.installed_scroll.horizontalScrollBar().maximum() == 0
            assert all(card.height() >= card.minimumSizeHint().height() for card in page._installed_cards.values()), \
                'Installed cards must not squeeze text below its minimum height'
            browser.search.setText('ALICE 完整说明')
            assert browser.count.text() == '1 / 16 个插件'
            browser.search.clear()
            browser.filter.setCurrentIndex(1)
            assert browser.count.text() == '8 / 16 个插件'
            check = page.checks['installed_00']
            check.setChecked(False)
            assert browser.count.text() == '7 / 16 个插件' and page.needs_restart()
            browser.filter.setCurrentIndex(2)
            assert browser.count.text() == '9 / 16 个插件'
            assert page.checks['installed_00'] is check and not check.isChecked()
            status = page.card_details['installed_00'][1]
            assert status.text() == status.toolTip() == '加载失败 · 重启后禁用'
            check.setChecked(True)
            assert not page.needs_restart() and dialog.confirm_button.isHidden()
            browser.filter.setCurrentIndex(3)
            assert browser.count.text() == '3 / 16 个插件'
            browser.filter.setCurrentIndex(0)
            browser.sort.setCurrentIndex(1)
            assert page.cards.itemAt(0).widget() is page._installed_cards['installed_15']
            browser.sort.setCurrentIndex(2)
            assert page.cards.itemAt(0).widget() is page._installed_cards['installed_02']
            details = page._show_installed_details('installed_00')
            assert entries[0]['reason'] in details.document.text()
            assert '完整更新记录末尾' in details.document.text()
            with patch.object(store, 'install_offer') as install:
                page.update_buttons['installed_00'].click()
                install.assert_called_once_with(offers[0])
            store.jobs.append(SimpleNamespace(key='installed_00', percent=45))
            store._busy(True)
            assert not page.update_buttons['installed_00'].isEnabled() and page.update_buttons['installed_00'].text() == '下载中…'
            store.jobs.clear()
            store._busy(False)
            details.close()
            offline = page._show_installed_details('installed_15')
            assert not page.update_buttons['installed_15'].isVisible(), 'No duplicate update control when this plugin has no update'
            offline.close()
            browser.search.setText('没有匹配的插件')
            assert page.empty.isVisible() and browser.count.text() == '0 / 16 个插件'
            hidden_card = page._installed_cards['installed_00']
            page.checks['installed_01'].setChecked(True)
            assert page.card_details['installed_01'][1].toolTip() == '未启用 · 重启后启用'
            page._store_installed('installed_02')
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            import shiboken6
            assert not shiboken6.isValid(hidden_card), 'Rebuild must also remove filtered-out cards'
            assert page.checks['installed_01'].isChecked(), 'Rebuild must retain unsaved choices'
            browser.search.clear()
            browser.sort.setCurrentIndex(0)
            for width in (900, 720):
                dialog.resize(width, 680)
                QTest.qWait(120)
                assert page.installed_scroll.horizontalScrollBar().maximum() == 0
                search_y = browser.search.mapTo(dialog, QPoint()).y()
                bar = page.installed_scroll.verticalScrollBar()
                bar.setValue(bar.maximum())
                app.processEvents()
                assert browser.search.mapTo(dialog, QPoint()).y() == search_y
                last = page.cards.itemAt(page.cards.count()-1).widget()
                assert last.mapTo(page.installed_scroll.viewport(), QPoint()).y() + last.height() <= page.installed_scroll.viewport().height() - 8
                assert page.installed_scroll.mapTo(dialog, QPoint()).y() + page.installed_scroll.height() <= dialog.height() - 8
            browser.search.setText('没有匹配的插件')
            with patch.object(manager, 'remove_plugin', create=True), patch.object(PluginRemovePrompt, 'exec', return_value=PluginRemovePrompt.Accepted):
                page._remove('installed_15', page._installed_cards['installed_15'])
            assert 'installed_15' not in page._installed_entries
            assert browser.count.text() == '0 / 15 个插件'
            dialog.close()
            dialog.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    theme.apply('dark')
    app.setStyleSheet(theme.qss())
    print('PASS: installed search, filters, selection retention, details, updates, rebuild, deletion and layout bounds')


def check_hosted_installed_cards(app, root):
    from types import SimpleNamespace

    entries = [dict(id=f'hosted_{i}', name=f'插件 {i}', version='1.0', description='测试',
                    enabled=i % 2 == 0, status='已加载' if i % 2 == 0 else '已禁用', reason='')
               for i in range(8)]
    enabled = [entry['id'] for entry in entries if entry['enabled']]
    manager = SimpleNamespace(catalog=lambda *, include_icons=True: [dict(entry) for entry in entries],
                              enabled=set(enabled), plugins_dir=str(root))
    key = entries[-1]['id']
    offer = dict(entries[-1], version='2.0', available=True, author='Example', notes='新版本说明')
    index = SettingsDialog.PAGE_INDEX['plugins']

    def check_selection(expected):
        assert page.enabled_plugins() == expected
        assert page.needs_restart() == (expected != enabled)
        assert dialog.auto_save.snapshot()['enabled_plugins'] == expected

    with patch.object(config, 'data_root', return_value=str(root)), patch.object(PluginStorePage, 'open_catalog'):
        for interrupt in (True, False):
            dialog = SettingsDialog({'seen_update_versions': {key: '2.0'}}, {}, plugin_manager=manager, hosted=True)
            dialog.setAttribute(Qt.WA_DontShowOnScreen)
            drafts = []
            dialog.auto_save.requested.connect(drafts.append)
            try:
                dialog.show()
                dialog.auto_save.start()
                dialog.nav.setCurrentRow(index)
                page = dialog.plugin_page
                assert isinstance(page.installed_loading, LoadingPlaceholder)
                assert page.installed_loading.isVisible() and not page.installed_scroll.isVisible()
                assert not page._installed_cards
                assert set(page._installed_entries) == set(page.checks) == {entry['id'] for entry in entries}
                check_selection(enabled)
                deadline = time.monotonic() + 8
                while not page._installed_cards and time.monotonic() < deadline:
                    app.processEvents()
                partial = set(page._installed_cards)
                assert partial and key not in partial and page.installed_loading.isVisible()
                assert len(partial) <= 2, 'A single turn must yield before creating the remaining cards'
                page.hide()
                assert not page._card_timer.isActive()
                page.show()
                assert page._card_timer.isActive() and set(page._installed_cards) == partial
                first = entries[0]['id']
                assert page._installed_authors[first].label.text() == '作者未知'
                page.store_page._catalog_ready([dict(entries[0], author='First')])
                assert page._installed_authors[first].label.text() == '@First'
                assert page.cards.count() == 0, 'Only lay out the filtered list when all cards are ready'
                with patch.object(manager, 'catalog', side_effect=OSError('unavailable')):
                    try:
                        page._store_installed(key)
                    except OSError:
                        pass
                    else:
                        raise AssertionError('Expected catalog read failure')
                assert set(page._installed_cards) == partial and page._card_timer.isActive()
                check_selection(enabled)
                assert dialog.auto_save.flush() and not drafts
                if interrupt:
                    dialog.close()
                    app.processEvents()
                    assert not dialog.isVisible() and not drafts
                    assert set(page._installed_cards) <= partial
                    continue

                page.tabs.setCurrentIndex(1)
                app.processEvents()
                assert not page.installed_loading.isVisible() and set(page._installed_cards) == partial
                page.tabs.setCurrentIndex(0)
                dialog.nav.setCurrentRow(-1)
                app.processEvents()
                assert set(page._installed_cards) == partial
                check = page.checks[key]
                check.setChecked(True)
                check_selection(enabled + [key])
                dialog.auto_save.flush()
                assert drafts == [{'enabled_plugins': enabled + [key]}]
                dialog.auto_save.acknowledge()
                page._store_installed(key)
                assert not page._installed_cards and page.checks[key].isChecked()
                check = page.checks[key]
                page.store_page._catalog_ready([offer])
                browser = page.installed_browser
                browser.search.setText('example')
                browser.filter.setCurrentIndex(3)
                dialog.nav.setCurrentRow(index)
                while page.installed_loading.isVisible() and time.monotonic() < deadline:
                    assert not page.installed_scroll.isVisible()
                    app.processEvents()
                assert not page.installed_loading.isVisible() and page.installed_scroll.isVisible()
                assert set(page._installed_cards) == set(page.checks) == set(page.update_buttons)
                assert page.checks[key] is check and check.isChecked()
                assert browser.count.text() == '1 / 8 个插件' and page.update_buttons[key].isVisible()
                assert page._installed_authors[key].label.text() == '@Example'
                assert '新版本说明' in page._show_installed_details(key).document.text()
                browser.search.clear()
                browser.filter.setCurrentIndex(0)
                assert page.cards.count() == len(entries)
                assert all(card.isAncestorOf(page.checks[name]) for name, card in page._installed_cards.items())
                check_selection(enabled + [key])
                assert dialog.auto_save.flush() and len(drafts) == 1
                check.setChecked(False)
                assert page.enabled_plugins() == enabled
                assert dialog.auto_save.snapshot()['enabled_plugins'] == enabled
                assert page.needs_restart(), 'Installation still requires restart after restoring selection'
                dialog.auto_save.flush()
                assert drafts == [{'enabled_plugins': enabled + [key]}, {'enabled_plugins': enabled}]
                dialog.auto_save.acknowledge()
            finally:
                dialog.close()
                dialog.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def check_remove_prompt(app):
    for mode in ('dark', 'light'):
        theme.apply(mode)
        app.setStyleSheet(theme.qss())
        for action, result in (('cancel', PluginRemovePrompt.Rejected),
                               ('escape', PluginRemovePrompt.Rejected),
                               ('close', PluginRemovePrompt.Rejected),
                               ('title-close', PluginRemovePrompt.Rejected),
                               ('enter', PluginRemovePrompt.Rejected),
                               ('delete', PluginRemovePrompt.Accepted)):
            name = '<b>国内直播平台</b>'
            prompt = PluginRemovePrompt(name)
            assert prompt.minimumWidth() == 440
            assert prompt.windowTitle() == '删除插件'
            assert prompt.plugin_title.text() == name
            assert prompt.plugin_title.textFormat() == Qt.PlainText
            assert name not in prompt.detail.text()
            assert prompt.cancel_button.text() == '取消' and prompt.cancel_button.isDefault()
            assert prompt.delete_button.text() == '删除'
            assert prompt.cancel_button.objectName() == 'IconButton'
            assert prompt.delete_button.objectName() == 'DangerButton'
            assert prompt.windowFlags() & Qt.FramelessWindowHint
            if action == 'cancel':
                prompt.setAttribute(Qt.WA_ShowWithoutActivating)
                prompt.move(-10000, -10000)
                prompt.show()
                app.processEvents()
                assert prompt.titlebar.close_button.isVisible()
                assert prompt.plugin_title.font().bold()
                assert prompt.plugin_title.fontMetrics().height() > prompt.detail.fontMetrics().height()
                assert prompt.plugin_title.x() == 0
                assert prompt.identity.geometry().bottom() < prompt.detail.geometry().top()
                image = prompt.grab().toImage()
                assert image.pixelColor(0, 0).alpha() == 0
                assert image.pixelColor(image.width() // 2, 5) == theme.qcolor(theme.BG)
            if action in ('escape', 'enter'):
                key = Qt.Key_Escape if action == 'escape' else Qt.Key_Return
                QTimer.singleShot(0, lambda prompt=prompt, key=key: QTest.keyClick(prompt, key))
            elif action == 'close':
                QTimer.singleShot(0, prompt.close)
            elif action == 'title-close':
                QTimer.singleShot(0, prompt.titlebar.close_button.click)
            else:
                button = prompt.cancel_button if action == 'cancel' else prompt.delete_button
                QTimer.singleShot(0, button.click)
            assert prompt.exec() == result
            prompt.deleteLater()
            app.processEvents()
    theme.apply('dark')
    app.setStyleSheet(theme.qss())


class Session:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


def settle(app, page):
    deadline = time.monotonic() + 8
    while page.jobs and time.monotonic() < deadline:
        app.processEvents()
        QTest.qWait(10)
    app.processEvents()
    assert not page.jobs, 'background operation must finish'


def check_download_reopen(app, root):
    from types import SimpleNamespace
    for hosted in (False, True):
        started, release = threading.Event(), threading.Event()
        messages = []
        with patch.object(app_module.QTimer, 'singleShot'):
            window = app_module.MainWindow([], [], state={'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}})
        if hosted:
            window._settings_process = SimpleNamespace(_send=messages.append, stop=lambda: None)
        plan = str(root / 'retained-update-plan.json')
        Path(plan).write_text('{}', encoding='utf-8')
        offer = {'version': '9.0', 'notes': 'New release'}

        def open_dialog():
            if hosted:
                window._settings_host_request({'kind': 'host-general', 'settings': window.settings,
                                               'shortcuts': window.shortcuts})
                dialog = window._settings_host.dialog
            else:
                dialog = window._create_settings_dialog()
            dialog.nav.setCurrentRow(SettingsDialog.PAGE_INDEX['updates'])
            return dialog

        def close_dialog(dialog):
            if hosted:
                window._close_settings_host()
            else:
                dialog.reject()
                dialog.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            app.processEvents()

        def download(_offer, destination, _client, cancelled, progress):
            progress(25, 100)
            started.set()
            while not release.wait(.01):
                if cancelled():
                    raise InterruptedError('Download interrupted on settings close')
            return str(destination)

        try:
            with patch.object(sys, 'frozen', True, create=True), \
                    patch.object(online, 'session', return_value=Session()), \
                    patch.object(online, 'download', side_effect=download) as downloading, \
                    patch.object(update_install, 'prepare', return_value=plan), \
                    patch.object(update_install, 'discard_plan') as discard:
                first = open_dialog()
                page = first.update_page
                page._release_ready(offer)
                page.action.click()
                assert started.wait(2)
                app.processEvents()
                assert page.download_progress.bar.value() == 25
                close_dialog(first)
                assert not page.stopping and len(page.jobs) == 1, 'Closing settings must keep the download'
                second = open_dialog()
                assert second.update_page is page and page.download_progress.bar.value() == 25
                assert not second.confirm_button.isEnabled(), 'Reopened settings must reflect the busy task'
                assert not page.action.isEnabled()
                close_dialog(second)
                release.set()
                settle(app, page)
                assert page.plan_path == plan, 'Download must finish while settings is closed'
                third = open_dialog()
                assert third.update_page is page and page.action.text() == '重启并更新'
                assert third.confirm_button.isEnabled()
                downloading.assert_called_once()
                discard.assert_not_called()
                page.action.click()
                assert page.install_requested
                if hosted:
                    assert sum(m['kind'] == 'host-request-save' for m in messages) == 1
                    window._close_settings_host()
                else:
                    assert third.result() == SettingsDialog.Accepted
                    third.deleteLater()
        finally:
            release.set()
            window._close_settings_host()
            window.close()
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            app.processEvents()
    print('PASS: same download/progress and prepared update after closing/reopening normal and hosted settings')
    with patch.object(app_module.QTimer, 'singleShot'):
        window = app_module.MainWindow([], [], state={'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}})
    page = window._get_update_page({})
    started, interrupted = threading.Event(), threading.Event()
    def wait_for_exit(cancelled, progress):
        started.set()
        while not cancelled():
            time.sleep(.01)
        interrupted.set()
    page.start(wait_for_exit, lambda _result: None)
    assert started.wait(2)
    window.close()
    settle(app, page)
    assert interrupted.wait(2) and page.stopping, 'Application exit must stop a hidden update task'
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def main():
    app = QApplication([])
    app.setStyleSheet(theme.qss())
    check_plugin_segments(app)
    check_remove_prompt(app)
    ui_thread = threading.get_ident()
    with tempfile.TemporaryDirectory(prefix='ddm-online-ui-') as temporary, patch.object(config, 'REPO', temporary), \
            patch('ddm.plugins.DEFAULT_PLUGINS_DIR', str(Path(temporary) / 'host-plugins')):
        root = Path(temporary)
        check_refresh_feedback(app, root / 'refresh')
        check_store_card_interruptions(app, root / 'interruptions')
        check_catalog_rate_limit(app, root / 'rate-limit')
        check_plugin_card_actions(app, root)
        check_store_browser(app, root)
        check_plugin_page_boundaries(app, root)
        check_installed_browser(app, root)
        check_hosted_installed_cards(app, root / 'hosted-installed')
        check_download_reopen(app, root)
        check_store_scroll(app, root)
        (root / f'RELEASE-{VERSION_TAG}.md').write_text('# 当前版本说明\n\n- 已完成的功能', encoding='utf-8')
        archive = root / 'plugin.zip'
        def write_package(version):
            with zipfile.ZipFile(archive, 'w') as package:
                package.writestr('global_live/plugin.json', json.dumps({
                    'id': 'global_live', 'name': '海外直播平台', 'description': 'Twitch / YouTube',
                    'version': version, 'min_app_version': '0.3'}))
                package.writestr('global_live/plugin.py', "raise RuntimeError('must not load before restart')")
        write_package('1.0')
        manager = PluginManager(plugins_dir=str(root / 'plugins'), enabled=[])
        saves = []
        manager._save_settings = lambda: saves.append(threading.get_ident())
        dialog = SettingsDialog({}, {}, plugin_manager=manager)
        dialog.show()
        assert dialog.nav.item(SettingsDialog.PAGE_INDEX['updates']).text() == '软件更新'
        dialog.nav.setCurrentRow(SettingsDialog.PAGE_INDEX['updates'])
        assert dialog.reset_button.isHidden()
        page = dialog.plugin_page.store_page
        offers = [{'id': 'global_live', 'name': '海外直播平台', 'description': 'Twitch / YouTube',
                   'version': '1.0', 'available': True,
                   'url': f'https://github.com/{online.PLUGIN_REPOSITORY}/releases/download/v1.0/global_live-1.0.zip',
                   'size': archive.stat().st_size, 'sha256': hashlib.sha256(archive.read_bytes()).hexdigest()}]
        with patch.object(online, 'session', return_value=Session()), \
                patch('ddm.signed_plugin_catalog.fetch', return_value=None), \
                patch.object(online, 'plugin_catalog', return_value=offers) as catalog, \
                patch.object(online, 'download', return_value=str(archive)):
            dialog.nav.setCurrentRow(SettingsDialog.PAGE_INDEX['plugins'])
            assert not page.refresh.isVisible()
            dialog.plugin_page.tabs.setCurrentIndex(1)
            settle(app, page)
            assert page.refresh.isVisible()
            assert not page.status.text()
            assert page.browser.isAncestorOf(page.refresh)
            assert not page.search.geometry().intersects(page.refresh.geometry())
            assert dialog.plugin_page.segments.buttons['store'].isChecked()
            original_button = page.buttons['global_live']
            dialog.plugin_page.tabs.setCurrentIndex(0)
            assert not page.refresh.isVisible()
            dialog.plugin_page.tabs.setCurrentIndex(1)
            settle(app, page)
            assert catalog.call_count == 1 and page.buttons['global_live'] is original_button
            page.refresh.click()
            settle(app, page)
            assert page.buttons['global_live'] is original_button, 'unchanged catalog must preserve displayed cards'
            assert page.buttons['global_live'].text() == '安装'
            page.buttons['global_live'].click()
            assert not dialog.confirm_button.isEnabled()
            settle(app, page)
            assert manager.enabled == {'global_live'} and saves == [ui_thread]
            assert dialog.plugin_page.checks['global_live'].isChecked()
            assert dialog.confirm_button.isVisible() and dialog.confirm_button.text() == '重启以应用'
            assert page.buttons['global_live'].text() == '已安装'
            assert not manager.plugins
            # 同 ID 更新暂存，原插件文件和禁用选择保留。
            dialog.plugin_page.checks['global_live'].setChecked(False)
            manager.enabled.clear()
            write_package('1.1')
            offers[0]['version'] = '1.1'
            page.refresh.click()
            settle(app, page)
            assert page.buttons['global_live'].text() == '更新'
            details = dialog.plugin_page._show_installed_details('global_live')
            assert dialog.plugin_page.update_buttons['global_live'].text() == '更新' and dialog.plugin_page.update_buttons['global_live'].isEnabled()
            dialog.plugin_page.update_buttons['global_live'].click()
            settle(app, page)
            assert page.buttons['global_live'].text() == '待重启'
            details = dialog.plugin_page._details['global_live']
            assert not details.isWindow() and dialog.plugin_page._detail_buttons['global_live'].isChecked()
            assert dialog.plugin_page.update_buttons['global_live'].text() == '待重启' and not dialog.plugin_page.update_buttons['global_live'].isEnabled()
            details.close()
            assert read_manifest(str(root / 'plugins' / 'global_live'), 'global_live')['version'] == '1.0'
            assert not dialog.plugin_page.checks['global_live'].isChecked()
            assert manager.enabled == set()
            cached_dialog = SettingsDialog({}, {}, plugin_manager=manager)
            cached_dialog.show()
            count = catalog.call_count
            cached_dialog.nav.setCurrentRow(SettingsDialog.PAGE_INDEX['plugins'])
            cached_dialog.plugin_page.tabs.setCurrentIndex(1)
            settle(app, cached_dialog.plugin_page.store_page)
            assert catalog.call_count == count, 'first store entry should use the fresh persisted catalog'
            assert cached_dialog.plugin_page.store_page.buttons['global_live'].text() == '待重启'
            cached_dialog.plugin_page.tabs.setCurrentIndex(0)
            cached_dialog.plugin_page.tabs.setCurrentIndex(1)
            settle(app, cached_dialog.plugin_page.store_page)
            assert catalog.call_count == count, 'tab switching must not repeatedly query the network'
            cached_dialog.close()
        update = dialog.update_page
        assert update.auto.isEnabled() and not update.auto.isChecked()
        assert '当前版本说明' in update.notes.toPlainText()
        with patch.object(online, 'app_release') as check, patch.object(online, 'download') as download:
            update.auto.click()
            assert dialog.settings()['auto_update'] is True
            check.assert_not_called()
            download.assert_not_called()
        offer = {'version': '0.3.1', 'notes': '修复内容', 'release_url': 'https://github.com/Lanpropro/DD_Monitor_CE/releases'}
        with patch.object(online, 'session', return_value=Session()), \
                patch.object(online, 'app_release', return_value=offer):
            update.check.click()
            settle(app, update)
            assert not update.action.isEnabled(), 'source checkout must not replace itself with EXE'
            assert update.notes.toPlainText() == '修复内容'
            assert update.notes_title.text() == '新版 0.3.1 更新说明'
        hotfix = dict(offer, version=VERSION, revision=1)
        dialog.nav.setCurrentRow(SettingsDialog.PAGE_INDEX['updates'])
        update._release_ready(hotfix)
        assert '热修复' in update.status.text() and '热修复' in update.notes_title.text()
        assert VERSION in update.status.text() and VERSION+'.1' not in update.status.text()
        from ddm.update_version import update_identity
        assert dialog.settings()['seen_update_versions']['app'] == update_identity(hotfix)
        update._release_ready(offer)
        dialog.nav.setCurrentRow(SettingsDialog.PAGE_INDEX['plugins'])
        # 已安装和商店卡片共用玻璃表面，区别于页面和旧的不透明灰底。
        from ddm.ui import SettingsSurface
        for tab in (0, 1):
            dialog.plugin_page.tabs.setCurrentIndex(tab)
            app.processEvents()
            card = next(card for card in dialog.plugin_page.tabs.currentWidget().findChildren(QFrame)
                        if card.objectName() == 'PluginCard' and card.isVisible())
            capture = dialog.grab().toImage()
            card_pixel = card.mapTo(dialog, QPoint(card.width() // 2, card.height() // 2))
            page_pixel = dialog.plugin_page.mapTo(dialog, QPoint(2, 2))
            assert isinstance(card, SettingsSurface)
            assert capture.pixelColor(card_pixel) != capture.pixelColor(page_pixel), 'plugin card material must be visible'
        stage = root / 'stage'
        stage.mkdir()
        plan_path = stage / 'update-plan.json'
        plan_path.write_text(json.dumps({'stage': str(stage), 'new_exe': 'DD监控室CE-v0.3.1.exe'}), encoding='utf-8')
        with patch.object(sys, 'frozen', True, create=True), \
                patch.object(online, 'session', return_value=Session()), \
                patch.object(online, 'download', return_value=str(archive)), \
                patch('ddm.online_ui.update_install.prepare', return_value=str(plan_path)):
            update._busy(False)
            update.action.click()
            settle(app, update)
            assert update.action.text() == '重启并更新'
            update.action.click()
            assert update.install_requested and dialog.result() == SettingsDialog.Accepted
            (root / update_install.RESULT).write_text(json.dumps({'message': '软件更新完成'}), encoding='utf-8')
            auto_dialog = SettingsDialog({'auto_update': True}, {}, plugin_manager=manager)
            auto_dialog.show()
            automatic = auto_dialog.update_page
            assert automatic.auto.isChecked()
            assert automatic.status.text() == '软件更新完成'
            assert automatic.action.text() == '请先检查更新' and not automatic.action.isEnabled()
            app.processEvents()
            pixel = lambda: automatic.action.grab().toImage().pixelColor(10, automatic.action.height() // 2)
            assert pixel() != theme.qcolor(theme.ACCENT), 'Unavailable update must not look like an active blue button'
            automatic._release_ready(offer)
            assert automatic.action.isEnabled() and automatic.action.text() == '下载更新'
            assert pixel() == theme.qcolor(theme.ACCENT)
            automatic._release_ready(None)
            assert not automatic.action.isEnabled() and automatic.action.text() == '已是最新版本'
            with patch.object(online, 'app_release', return_value=None), \
                    patch.object(online, 'release_notes', side_effect=online.requests.HTTPError('offline')), \
                    patch.object(online, 'download') as download:
                automatic.check.click()
                settle(app, automatic)
                assert '当前版本说明' in automatic.notes.toPlainText()
                assert automatic.notes_title.text() == f'当前版本 {VERSION} 更新说明'
                assert automatic.auto.isEnabled() and not automatic.action.isEnabled()
                assert automatic.action.text() == '已是最新版本'
                download.assert_not_called()
            with patch.object(online, 'app_release', return_value=None), \
                    patch.object(online, 'release_notes', return_value='# 发布后修改的当前版本说明'):
                automatic.check.click()
                settle(app, automatic)
                assert automatic.notes.toPlainText() == '发布后修改的当前版本说明'
            with patch.object(online, 'app_release', side_effect=OSError('offline')), \
                    patch.object(online, 'download') as download:
                automatic.check.click()
                settle(app, automatic)
                assert '文件读写失败' in automatic.status.text() and automatic.auto.isEnabled()
                assert automatic.action.text() == '请先检查更新' and automatic.check.isEnabled()
                assert '当前版本说明' in automatic.notes.toPlainText(), 'network failure must preserve current notes'
                download.assert_not_called()
            with patch.object(online, 'app_release', return_value=dict(offer, notes='# 新版\n\n- 修复内容')), \
                    patch.object(online, 'download', return_value=str(archive)) as download:
                automatic.check.click()
                assert not auto_dialog.confirm_button.isEnabled()
                settle(app, automatic)
                download.assert_not_called()
                with patch.object(online, 'download', side_effect=OSError('download failed')):
                    automatic.action.click()
                    settle(app, automatic)
                    assert '文件读写失败' in automatic.status.text()
                    assert automatic.action.isEnabled() and automatic.action.text() == '下载更新'
                    assert not automatic.plan_path
                automatic.action.click()
                settle(app, automatic)
                download.assert_called_once()
                assert automatic.plan_path == str(plan_path)
                assert automatic.action.text() == '重启并更新'
                assert not automatic.install_requested and automatic.auto.isEnabled()
                assert '新版' in automatic.notes.toPlainText() and '# 新版' not in automatic.notes.toPlainText()
                automatic.action.click()
                assert automatic.install_requested and auto_dialog.result() == SettingsDialog.Accepted
            auto_dialog.close()
        with patch.object(app_module.QProcess, 'startDetached', return_value=(True, 123)) as launch:
            assert app_module._launch_update(str(plan_path))
            launch.assert_called_once_with(str(stage / 'DD监控室CE-v0.3.1.exe'),
                                           ['--apply-update', str(plan_path)], str(stage))
        dialog.close()
        # 更新按钮复用正常关闭流程，录制必须收尾，不能跳过保存。
        class InstallDialog(SettingsDialog):
            def exec(self):
                self.update_page.plan_path = str(plan_path)
                self.update_page.install_requested = True
                self.confirm_button.click()
                return self.result()
        with patch.object(app_module.MainWindow, 'refresh_status'), \
                patch.object(app_module.MainWindow, 'refresh_stats'), \
                patch.dict(os.environ, {'DDM_SETTINGS_PROCESS': '0'}), \
                patch.object(app_module, 'SettingsDialog', InstallDialog), patch.object(config, 'save') as save:
            window = app_module.MainWindow([], [], state={'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}})
            shutdown = window.recorder.shutdown
            with patch.object(window.recorder, 'shutdown', wraps=shutdown) as finish, \
                    patch('ddm.update_transition.start_transition') as transition:
                assert window.open_settings('updates')
                transition.assert_called_once_with()
                assert window._update_transition is transition.return_value
                assert window._closing and window._update_plan == str(plan_path)
                assert not window._restart_requested and save.called
                finish.assert_called_once()
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        # 下载取消后等待工作线程退出，避免销毁仍运行的 QThread。
        standalone = OnlinePage()
        started = threading.Event()
        def wait_for_cancel(cancelled, progress):
            started.set()
            while not cancelled():
                time.sleep(0.01)
            return None
        called = []
        standalone.start(wait_for_cancel, called.append)
        assert started.wait(2)
        standalone.stop()
        settle(app, standalone)
        assert not called
        standalone.close()
        store = PluginStorePage(manager)
        store.resize(600, 400)
        credit_offer = {'id': 'bili_live', 'name': 'B站直播互动', 'description': '发送弹幕、表情和礼物',
                        'version': '1.0', 'available': True, 'author': 'reon-nynes'}
        store.show_offers([credit_offer])
        store.show(); app.processEvents()
        card = store.cards.itemAt(0).widget()
        credit = card.findChild(QLabel, 'PluginAuthor')
        assert credit is not None and credit.text() == '@reon-nynes'
        assert credit.textFormat() == Qt.PlainText
        where = credit.mapTo(card, QPoint(0, 0))
        assert card.rect().contains(credit.mapTo(card, credit.rect().bottomRight()))
        store.show_offers([{k: v for k, v in credit_offer.items() if k != 'author'}])
        assert store.cards.itemAt(0).widget().findChild(QLabel, 'PluginAuthor').text() == 'DD 监控室 CE 官方'
        store.close()
    print('PASS: store install/update, UI-thread saves, independent software update, cancel, restart and recording shutdown')


if __name__ == '__main__':
    main()
