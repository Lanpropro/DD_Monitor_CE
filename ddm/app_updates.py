"""Automatic update checks and notifications; the window owns tasks, offers and UI."""
from math import ceil
import sys
from time import time

from . import config as config_module
from . import version as version_module
from . import startup_timing
from .update_version import release_label, running_revision, update_identity


UPDATE_CHECK_INTERVAL = 12 * 60 * 60


def _schedule_check(timer, deadline):
    # A wall-clock deadline counts time asleep toward the next check.
    now = time()
    remaining = 0 if deadline is None else deadline - now
    if remaining > 0:
        timer.start(min(ceil(remaining * 1000), UPDATE_CHECK_INTERVAL * 1000))
        return None
    timer.start(UPDATE_CHECK_INTERVAL * 1000)
    return now + UPDATE_CHECK_INTERVAL


class AppUpdates:
    def __init__(self, host):
        self.host = host
        self._next_app_check_at = None
        self._next_plugin_check_at = None

    def plugin_downloads(self):
        host = self.host
        if getattr(host, '_plugin_downloads', None) is None:
            from .plugin_downloads import PluginDownloads
            host._plugin_downloads = PluginDownloads(host.plugins, host)
            host._plugin_downloads.changed.connect(self._plugin_transfer_changed)
            host._plugin_downloads.installed.connect(lambda result: host._set_plugin_updates(
                host._plugin_catalog_offers))
        return host._plugin_downloads

    def _plugin_transfer_changed(self, key):
        host = self.host
        if host._update_notice is None or key not in host._update_notice._update_rows:
            host._show_update_notice()
        if host._update_notice is not None:
            host._update_notice.set_transfer(key, self.plugin_downloads().states[key])

    def app_transfer_changed(self, state):
        host = self.host
        if host._update_notice is None or 'app' not in host._update_notice._update_rows:
            host._show_update_notice()
        if host._update_notice is not None:
            host._update_notice.set_transfer('app', state)

    def start_notice_update(self, key):
        host = self.host
        if host._closing:
            return
        page = host._get_update_page(host.settings) if key == 'app' else getattr(host, '_app_update_page', None)
        if key == 'app':
            if not page.jobs and not page.plan_path and host._available_update:
                page._release_ready(host._available_update)
            if page.plan_path:
                downloads = getattr(host, '_plugin_downloads', None)
                if page.jobs or (downloads and downloads.jobs):
                    return
                self.restart_updates(page)
            else:
                page.download_update()
        else:
            downloads = self.plugin_downloads()
            if downloads.states.get(key, {}).get('phase') == 'ready':
                if downloads.jobs or (page is not None and page.jobs):
                    return
                self.restart_updates(page)
            else:
                offer = next((entry for entry in host._plugin_update_offers if entry['id'] == key), None)
                if offer:
                    downloads.start(offer)

    def download_notice_updates(self, history_key):
        if self.host._closing:
            return
        notice = self.show_update_notice(reopen=history_key)
        if notice is not None:
            notice._open()

    def restart_updates(self, page):
        """Reuse the settings save handshake before closing an open settings session."""
        host = self.host
        app_ready = page is not None and bool(page.plan_path)
        session = getattr(host, '_settings_host', None)
        if session is not None:
            if app_ready:
                session.dialog.update_page.install_requested = True
            else:
                session.dialog.plugin_page._files_changed = True
            session.client._send({'kind': 'host-request-save'})
            return
        from PySide6.QtWidgets import QApplication
        from .dialogs import SettingsDialog
        dialog = QApplication.activeModalWidget()
        if isinstance(dialog, SettingsDialog) and dialog.parentWidget() is host:
            if app_ready:
                dialog.update_page.install_requested = True
            else:
                dialog.plugin_page._files_changed = True
            dialog._save()
            return
        if app_ready:
            page.install_requested = True
            host._update_plan = page.plan_path
        else:
            host._restart_requested = True
        host.close()

    def check_startup_update(self) -> None:
        self.host._check_startup_plugins()
        self.check_app_update_if_due()

    def sync_app_check_setting(self):
        host = self.host
        self._next_app_check_at = None
        if host.settings.get('auto_update', False):
            if not host._startup_update_timer.isActive():
                host._app_update_timer.start(0)
        else:
            host._app_update_timer.stop()

    def check_app_update_if_due(self):
        host = self.host
        if host._closing or not host.settings.get('auto_update', False):
            return
        deadline = _schedule_check(host._app_update_timer, self._next_app_check_at)
        if deadline is None:
            return
        self._next_app_check_at = deadline
        if host._startup_update_task is not None:
            return
        from . import online
        from .online_ui import OnlineTask
        def check(cancelled, progress):
            with online.session() as client:
                return online.app_release(client, version_module.VERSION,
                    running_revision(config_module.REPO), cancelled=cancelled)
        task = OnlineTask(check, None, host)
        host._startup_update_task = task
        task.succeeded.connect(host._startup_update_ready)
        task.failed.connect(host._startup_update_failed)
        task.finished.connect(host._startup_update_finished)
        task.start()

    def startup_update_ready(self, payload) -> None:
        host = self.host
        offer = payload[1]
        if host._closing or not host.settings.get("auto_update", False) or not offer:
            return
        page = getattr(host, '_app_update_page', None)
        if page is not None and (page.jobs or page.plan_path):
            return
        if page is not None and page.offer and update_identity(page.offer) == update_identity(offer):
            page.offer = offer
        host._set_app_update(offer)
        if update_identity(offer) not in (host.settings.get('notified_app_updates') or ()):
            host._show_update_notice()

    def set_app_update(self, offer):
        host = self.host
        host._available_update = offer
        dialog = getattr(host, '_local_settings_dialog', None)
        if dialog is not None:
            dialog.set_guide_offer(offer)
        host._mark_updates()

    def set_plugin_updates(self, offers):
        host = self.host
        from .online_ui import plugin_update_offers
        include_preview = host.settings.get('plugin_preview_updates', False)
        host._plugin_catalog_offers = [offer for offer in offers if include_preview or not offer.get('prerelease')]
        with startup_timing.step('plugin_offers'):
            host._plugin_update_offers = plugin_update_offers(host.plugins, host._plugin_catalog_offers)
        host._mark_updates()

    def mark_updates(self):
        host = self.host
        from .online_ui import set_update_dot
        seen = host.settings.get('seen_update_entry_versions') or {}
        offer = host._unread_app_update()
        active = bool((offer and seen.get('app') != update_identity(offer)) or any(
            seen.get(entry['id']) != entry['version'] for entry in host._unread_plugin_updates()))
        set_update_dot(host.sidebar.settings_button, active)
        host.sidebar.settings_button.setToolTip('有新版本，打开设置查看' if active else '打开设置')

    def unread_app_update(self):
        host = self.host
        seen = host.settings.get('seen_update_versions') or {}
        return host._available_update if (host._available_update
            and seen.get('app') != update_identity(host._available_update)) else None

    def unread_plugin_updates(self):
        host = self.host
        seen = host.settings.get('seen_update_versions') or {}
        return [offer for offer in host._plugin_update_offers
                if seen.get(offer['id']) != offer['version']]

    def remember_updates(self, versions):
        host = self.host
        host.settings['seen_update_versions'] = dict(versions)
        host._mark_updates()
        config_module.save(host.current_state())

    def remember_dismissed_updates(self, versions):
        host = self.host
        previous = host.settings.get('dismissed_update_versions') or {}
        dismissed = {**previous, **versions}
        if not host._closing and dismissed != previous:
            host.settings['dismissed_update_versions'] = dismissed
            config_module.save(host.current_state())

    def check_plugin_updates_if_due(self):
        host = self.host
        if host._closing:
            return
        deadline = _schedule_check(host._plugin_update_timer, self._next_plugin_check_at)
        if deadline is None:
            return
        self._next_plugin_check_at = deadline
        if host._startup_plugin_task is not None:
            return
        # Disabled or failed installations still qualify for updates.
        with startup_timing.step('plugin_check'):
            if not host.plugins.plugins and not host.plugins.catalog(include_icons=False):
                return
        from . import online
        from .online_ui import OnlineTask
        from .plugin_catalog_api import plugin_catalog_path
        include_preview = bool(host.settings.get('plugin_preview_updates', False))
        path = plugin_catalog_path(config_module.data_root(), include_preview)
        def check(cancelled, progress):
            with online.session() as client:
                return online.cached_plugin_catalog(client, version_module.VERSION, path,
                    include_preview=include_preview, cancelled=cancelled)
        task = OnlineTask(check, None, host)
        host._startup_plugin_task = task
        task.succeeded.connect(host._startup_plugins_ready)
        task.failed.connect(host._startup_update_failed)
        task.finished.connect(host._startup_plugins_finished)
        task.start()

    def startup_plugins_ready(self, payload):
        host = self.host
        if host._closing:
            return
        host._set_plugin_updates(payload[1])
        notified = host.settings.get('notified_plugin_updates') or {}
        if any(offer['version'] not in notified.get(offer['id'], ())
               for offer in host._unread_plugin_updates()):
            host._show_update_notice()

    def startup_plugins_finished(self):
        host = self.host
        task = host.sender()
        if task is host._startup_plugin_task:
            host._startup_plugin_task = None
        task.deleteLater()

    def show_update_notice(self, *, reopen=None):
        host = self.host
        from .online_ui import UpdateNotice
        page = getattr(host, '_app_update_page', None)
        downloads = getattr(host, '_plugin_downloads', None)
        app_offer = host._available_update if page is not None and page.download_state else host._unread_app_update()
        plugin_offers = {offer['id']: offer for offer in host._unread_plugin_updates()}
        if downloads is not None:
            plugin_offers.update(downloads.offers)
        dismissed = dict(host.settings.get('dismissed_update_versions') or {})
        if reopen is not None:
            _, app_version, plugins = reopen
            for key, version in (('app', app_version), *plugins):
                if dismissed.get(key) == version:
                    dismissed.pop(key)
        app_version = update_identity(app_offer) if app_offer else ''
        notified = host.settings.get('notified_app_updates') or ()
        notice = host._update_notice
        continuing_app = bool((page is not None and page.download_state) or
                              (notice is not None and notice.isVisible() and
                               notice._offered_versions.get('app') == app_version))
        reopened_app = reopen is not None and reopen[1] == app_version
        if app_offer and (dismissed.get('app') == app_version or
                          (reopen is not None and not reopened_app) or
                          (app_version in notified and not (continuing_app or reopened_app))):
            app_offer = None
        notified_plugins = host.settings.get('notified_plugin_updates') or {}
        visible_versions = notice._offered_versions if notice is not None and notice.isVisible() else {}
        reopened_plugins = dict(reopen[2]) if reopen is not None else {}
        transfers = downloads.offers if downloads is not None else {}
        plugin_rows = []
        new_plugins = []
        for key, offer in plugin_offers.items():
            version = offer['version']
            if dismissed.get(key) == version or (reopen is not None and reopened_plugins.get(key) != version):
                continue
            if version not in notified_plugins.get(key, ()):
                new_plugins.append(offer)
            elif not (key in transfers or visible_versions.get(key) == version or reopened_plugins.get(key) == version):
                continue
            plugin_rows.append(offer)
        if not app_offer and not plugin_rows:
            return
        if host._update_notice is None:
            host._update_notice = UpdateNotice(host)
            host._update_notice.activated.connect(lambda: host.open_settings(
                "updates" if "app" in host._update_notice._update_rows else "plugins"))
            host._update_notice.dismissed.connect(self.remember_dismissed_updates)
            host._update_notice.updateRequested.connect(self.start_notice_update)
        host._update_notice.show_offer(app_offer or {'version': ''},
            persistent=host.settings.get('notice_persist_updates', True))
        entries = ([dict(key='app', title='软件 v' + release_label(app_offer),
                         version=update_identity(app_offer), release_tag=app_offer.get('release_tag'),
                         published_at=app_offer.get('published_at'), notes=app_offer.get('notes'),
                         enabled=bool(getattr(sys, 'frozen', False)),
                         hint='' if getattr(sys, 'frozen', False) else '源码版请通过仓库更新')]
                   if app_offer else [])
        entries.extend(dict(key=offer['id'], title=offer['name'] + ' v' + offer['version'], version=offer['version'],
                            published_at=offer.get('published_at'), notes=offer.get('notes'))
                       for offer in plugin_rows)
        host._update_notice.set_updates(entries)
        if page is not None and page.download_state:
            host._update_notice.set_transfer('app', page.download_state)
        if downloads is not None:
            for key, state in downloads.states.items():
                host._update_notice.set_transfer(key, state)
        new_app = app_offer and app_version not in notified
        history_app, history_plugins = app_offer, plugin_rows
        if reopen is None and (new_app or new_plugins):
            history_app = app_offer if new_app else None
            history_plugins = new_plugins
        parts = []
        if history_app:
            parts.append('软件有新版 v' + release_label(history_app))
        if history_plugins:
            parts.append(f'{len(history_plugins)} 个插件可更新')
        center = host.sidebar.notification_button.center
        history_key = ('update', update_identity(history_app) if history_app else '',
                       tuple(sorted((offer['id'], offer['version']) for offer in history_plugins)))
        entry = center.add(' · '.join(parts), kind='update',
            callback=lambda: self.download_notice_updates(history_key),
            action='下载更新',
            secondary_callback=lambda page='updates' if history_app else 'plugins': host.open_settings(page),
            secondary_action='查看设置详情', key=history_key)
        host._update_notice.track_history((center, entry))
        if new_app:
            host.settings['notified_app_updates'] = [*notified, app_version]
        if new_plugins:
            host.settings['notified_plugin_updates'] = {
                **notified_plugins,
                **{offer['id']: [*notified_plugins.get(offer['id'], ()), offer['version']]
                   for offer in new_plugins},
            }
        if new_app or new_plugins:
            config_module.save(host.current_state())
        return host._update_notice

    def startup_update_failed(self, payload) -> None:
        host = self.host
        if not host._closing:
            print(f"[更新检查] {payload[1]}", file=sys.stderr, flush=True)

    def startup_update_finished(self) -> None:
        host = self.host
        task = host.sender()
        if task is host._startup_update_task:
            host._startup_update_task = None
        task.deleteLater()
