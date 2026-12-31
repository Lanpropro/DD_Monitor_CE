"""在同一窗口内切换平台、登录和勾选关注。"""
import sys
import time
from copy import deepcopy

from PySide6.QtCore import QRectF, QThread, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QRegion
from PySide6.QtWidgets import (QDialog, QFileDialog, QLabel,
                              QStackedWidget, QVBoxLayout, QWidget)

from . import bili, bili_request_policy, theme
from .bili import FollowLoader
from .bili_follow import FollowRead
from .bili_follow_cache import FollowCache
from .bili_follow_selection import SelectedFollowLookup
from .legacy_follow_preview import LegacyFollowPreview
from .youtube_follow_preview import YouTubeFollowPreview
from .room_configuration import read_legacy_follows
from .room_dialogs import FollowImportDialog
from .account_widgets import AccountRow
from .settings_backdrop import apply_frame
from .corner_geometry import continuous_path
from .panel_resize import WindowResize
from .ui.basics import ActionButton
from .ui.progress import SettingsProgressBar


from .account_workers import (FollowAccountResolver)
from .follow_import_ui import AccountImportBar, paint_import_surface


_LEGACY_SOURCE = "legacy_config"


class AccountPlatformDialog(QDialog):
    read_only_preview = False

    def __init__(self, owner, providers, *, import_follows=False, platform_kind="bilibili", reauthenticate=False):
        super().__init__(owner)
        self.owner = owner
        self.providers = {p.kind: p for p in providers.values()}
        self.import_follows = import_follows
        self._native_corners = False
        # A transparent Windows dialog can pass clicks through WebEngine to the window behind it.
        self._opaque_login = sys.platform == "win32"
        self.setWindowFlag(Qt.FramelessWindowHint, True)
        WindowResize(self)
        if not self._opaque_login:
            self.setAttribute(Qt.WA_TranslucentBackground)
        self.setProperty("customControlSurface", True)
        theme.signals().changed.connect(self.update)
        self.reauthenticate = reauthenticate
        self._reauthenticate_kind = platform_kind
        self.rooms = []
        self._account_resolver = None
        self.folder_id = ""
        self.pending_count = 0
        self.kind = ""
        self.page = None
        # 保留浏览器的控件树，避免切换时销毁或迁移窗口的图形渲染层。
        self._platform_pages = {}
        self._follow_pages = {}
        self._bili_selection = None
        self._bili_loader = None
        self._bili_read = None
        self._verification_dialog = None
        self._bili_verification = None
        self._bili_login_expired = False
        self._pending_rooms = None
        self._closing_result = None
        self._pending_platform = ""
        self.setWindowTitle("导入关注" if import_follows else "登录")
        self.layout_box = QVBoxLayout(self)
        self.layout_box.setContentsMargins(12, 10, 12, 10)
        self.layout_box.setSpacing(8)
        labels = [("bilibili", "哔哩哔哩" if import_follows else "B站")]
        labels.extend((p.kind, p.label) for p in self.providers.values() if p.kind != "bilibili")
        if import_follows:
            labels.append((_LEGACY_SOURCE, "从旧版配置导入"))
        self.account_bar = AccountImportBar(labels, self, login_only=not import_follows)
        self.account_bar.platform.selectionRequested.connect(self.select_platform)
        self.layout_box.addWidget(self.account_bar)
        self.platform_buttons = self.account_bar.platform.buttons
        if import_follows:
            self.import_bar = self.account_bar
            self.import_bar.refresh.clicked.connect(lambda: self.select_platform(self.kind, reread=True))
            if owner.property("guideImportHint"):
                hint = QLabel(owner.property("guideImportHint"), self)
                hint.setObjectName("guideImportHint")
                hint.setWordWrap(True)
                self.layout_box.addWidget(hint)
        self._update_platform_labels()
        self.pages = QStackedWidget(self)
        # WebEngine promotes this ancestor; do it before the visible HWND exists.
        self.pages.setAttribute(Qt.WA_NativeWindow)
        self.layout_box.addWidget(self.pages, 1)
        self.select_platform(platform_kind)

    def _update_platform_labels(self):
        picker = self.account_bar.platform
        picker.set_current(self.kind)
        if self.import_follows:
            account = self.owner._accounts.get(self.kind, {})
            logged = bool(bili.SESSION_DATA) if self.kind == "bilibili" else bool(account) and not account.get("_login_expired")
            local_file = self.kind == _LEGACY_SOURCE
            self.import_bar.account.setVisible(not local_file)
            self.import_bar.refresh.setVisible(not local_file)
            if self.kind == "bilibili" and self._bili_login_expired:
                self.import_bar.set_account({"uname": "登录已失效"}, self.kind)
            elif self.kind == "bilibili" and self._bili_verification and not account.get("uname"):
                self.import_bar.set_account({**account, "uname": "待验证"}, self.kind)
            elif not local_file:
                self.import_bar.set_account((account or {"uname": "已登录"}) if logged else {}, self.kind)
            self.import_bar.refresh.setEnabled(not local_file and isinstance(self.page, FollowImportDialog)
                                               and not self.page.property("loading"))
            return
        for kind, button in self.platform_buttons.items():
            label = button.text()
            logged = bool(bili.SESSION_DATA) if kind == "bilibili" else (
                kind in self.owner._accounts and not self.owner._accounts[kind].get("_login_expired"))
            backend = getattr(self.providers.get(kind), 'playback_account', None)
            if backend is not None:
                logged = backend.status() == 'verified'
            button.setProperty("loggedIn", logged)
            button.setToolTip(f"{label} · 已登录" if logged else label)
            button.setAccessibleName(button.toolTip())
            picker.actions[kind].setText(f"{label}（已登录）" if logged else label)
            button.style().unpolish(button)
            button.style().polish(button)

    def _busy(self, busy):
        self._update_platform_labels()
        page = self._platform_pages.get(self.kind)
        can_switch = page is not None and page._interactive_read and self._closing_result is None
        self.account_bar.platform.setEnabled(not busy or can_switch)
        if self.import_follows:
            self.import_bar.refresh.setEnabled(not busy and self.kind != _LEGACY_SOURCE
                                               and isinstance(self.page, FollowImportDialog)
                                               and not self.page.property("loading"))
        if not busy and self._pending_platform and self._closing_result is None:
            kind, self._pending_platform = self._pending_platform, ""
            self.select_platform(kind)

    def _clear_page(self):
        if self._verification_dialog is not None:
            self._verification_dialog.reject()
        if self.page is not None:
            old = self.page
            browser_page = old in self._platform_pages.values()
            retained = browser_page or old in self._follow_pages.values()
            if not retained:
                if isinstance(old, LegacyFollowPreview):
                    old.stop_lookup()
                old.blockSignals(True)
                if isinstance(old, QDialog):
                    old.reject()
            self.pages.removeWidget(old)
            old.hide()
            if browser_page and hasattr(old, "browser"):
                old.browser.stop()
            if not retained:
                old.deleteLater()
            self.page = None

    def _set_page(self, page):
        self._clear_page()
        self._update_platform_labels()
        self.page = page
        size = page.property("preferredSize") or page.size()
        page.setProperty("preferredSize", size)
        if page.parentWidget() is not self.pages or page.isWindow():
            page.setParent(self.pages, Qt.Widget)
        self.pages.addWidget(page)
        self.pages.setCurrentWidget(page)
        if (isinstance(page, QDialog) and page not in self._platform_pages.values()
                and page not in self._follow_pages.values()):
            page.finished.connect(self._page_finished)
        page.show()
        if not self.import_follows or not self.isVisible():
            available = self.owner.screen().availableGeometry()
            width = min(size.width() + 24, available.width() - 24)
            if (self.import_follows or getattr(self.owner, "orientation", "") == "portrait") and self.owner.width() >= 400:
                width = min(width, self.owner.width())
            self.resize(width, min(size.height() + self.layout_box.itemAt(0).sizeHint().height() + 24,
                                   available.height() - 40))
        self._update_platform_labels()
        self.layout_box.activate()
        if self.isVisible():
            self._center_on_owner()

    def _center_on_owner(self):
        screen = self.owner.screen().availableGeometry()
        target = self.owner.frameGeometry().center() if self.owner.isVisible() else screen.center()
        frame = self.frameGeometry()
        frame.moveCenter(target)
        x = max(screen.left(), min(frame.left(), screen.right() - frame.width() + 1))
        y = max(screen.top(), min(frame.top(), screen.bottom() - frame.height() + 1))
        self.move(x, y)

    def paintEvent(self, event):
        paint_import_surface(self, native_corners=self._native_corners)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._opaque_login and not self._native_corners:
            outline = continuous_path(QRectF(self.rect()), 22)
            self.setMask(QRegion(outline.toFillPolygon().toPolygon()))

    def showEvent(self, event):
        super().showEvent(event)
        if self._opaque_login:
            self._native_corners = apply_frame(self, theme.is_light())
            if self._native_corners and not self.mask().isEmpty():
                self.clearMask()
        self._center_on_owner()

    def _select_platform_control(self, kind):
        self.account_bar.platform.set_current(kind)

    def select_platform(self, kind, *, reread=False):
        if self._closing_result is not None or (kind == self.kind and not reread):
            return
        if not self.account_bar.platform.isEnabled():
            return
        if reread and kind == "bilibili" and self._bili_loader is not None:
            return
        page = self._platform_pages.get(self.kind)
        if page is not None and page._worker is not None:
            self._pending_platform = kind
            self._select_platform_control(self.kind)
            page.cancel_read()
            return
        if self._account_resolver is not None:
            self._account_resolver.requestInterruption()
            old_page = self._follow_pages.get(self.kind)
            if hasattr(old_page, "resolve_button"):
                old_page._resolve_cursor = self._account_resolver.next_index
                old_page.resolve_button.setText("继续识别")
                old_page.resolve_button.setEnabled(True)
            self._account_resolver = None
        if reread:
            self._follow_pages.pop(kind, None)
        if self.kind == "bilibili" and self._bili_loader is None:
            self._bili_read = None
            self._bili_verification = None
            self._bili_login_expired = False
        self._clear_page()
        self.kind = kind
        self._select_platform_control(kind)
        provider = self.providers.get(kind)
        if not self.import_follows and getattr(provider, 'playback_account', None) is not None:
            from .playback_account_ui import PlaybackAccountPage
            page = self._platform_pages.get(kind)
            if page is None:
                page = self._platform_pages[kind] = PlaybackAccountPage(provider, self)
                page.busyChanged.connect(self._busy)
                page.stateChanged.connect(self._update_platform_labels)
                page.stateChanged.connect(self.owner._render_account)
                page.identityChanged.connect(lambda: self._playback_identity_changed(kind))
                page.finished.connect(lambda result: self._page_finished(result, page))
                self.owner._render_account(load_avatar=False)
            page.refresh_status()
            self._set_page(page)
            return
        notice = getattr(self.providers.get(kind), "account_login_notice", "")
        if notice:
            page = QWidget()
            page.resize(560, 220)
            layout = QVBoxLayout(page)
            label = QLabel(notice)
            label.setWordWrap(True)
            layout.addWidget(label)
            layout.addStretch()
            self._set_page(page)
            return
        if not self.import_follows and not (self.reauthenticate and kind == self._reauthenticate_kind) and (bili.SESSION_DATA if kind == "bilibili"
                                        else kind in self.owner._accounts and
                                        not self.owner._accounts[kind].get("_login_expired")):
            account = self.owner._accounts.get(kind, {"uname": "B站账号"})
            page = QWidget()
            page.resize(560, 220)
            layout = QVBoxLayout(page)
            layout.addWidget(QLabel("此平台已登录"))
            row = AccountRow(page)
            row.set_account(account.get("uname") or str(account.get("uid") or "已登录"),
                            account.get("_pixmap"), platform=kind, uid=account.get("uid"))
            row.arrow.hide()
            layout.addWidget(row)
            layout.addStretch()
            self._set_page(page)
            return
        if self.import_follows and not reread and kind in self._follow_pages:
            self._set_page(self._follow_pages[kind])
            if kind == "bilibili" and self.page.property("loading") and self._bili_loader is None:
                self._finish_bili_page()
            return
        if self.import_follows and kind == _LEGACY_SOURCE:
            self._show_legacy_source()
            return
        if self.import_follows and kind == "douyin" and not reread:
            cache = getattr(self.owner, "_douyin_follow_cache", None)
            uid = self.owner._accounts.get(kind, {}).get("uid")
            if uid and cache is not None and cache["uid"] == str(uid):
                self._show_rooms(deepcopy(cache["rooms"]))
                return
        if kind == "bilibili":
            if self.import_follows and bili.SESSION_DATA:
                self._load_bili()
            else:
                self._show_bili_login()
        else:
            from .platform_login import PlatformFollowDialog
            from .oauth_login import OAuthAccountDialog
            from .browser_account_dialog import BrowserAccountDialog, prefer_browser_login
            page = self._platform_pages.get(kind)
            if page is None:
                force_login = self.reauthenticate and kind == self._reauthenticate_kind
                youtube_login = kind == 'youtube' and (force_login or
                    self.owner._accounts.get(kind, {}).get('_login_expired', False))
                auto_read = self.import_follows and kind in self.owner._accounts and not youtube_login
                browser_login = prefer_browser_login(provider, self.owner, reauthenticate=force_login)
                dialog_type = (BrowserAccountDialog if browser_login else
                               OAuthAccountDialog if getattr(self.providers[kind], "oauth_provider", "") else
                               PlatformFollowDialog)
                page = dialog_type(self.providers[kind], self.pages, owner=self.owner,
                                   login_only=not self.import_follows, embedded=True,
                                   defer_login=auto_read or dialog_type is PlatformFollowDialog)
                page.accountCleared.connect(self.owner._clear_platform_account)
                page.accountCleared.connect(lambda _kind: self._update_platform_labels())
                page.busyChanged.connect(self._busy)
                page.finished.connect(lambda result, p=page: self._page_finished(result, p))
                page.readFailed.connect(lambda _reason, p=page: self._platform_failed(p))
                self._platform_pages[kind] = page
                if (force_login or youtube_login) and dialog_type is BrowserAccountDialog:
                    page._cookies = []
                    if page.guide:
                        page.guide.ready()
                    if force_login:
                        self.reauthenticate = False
                if auto_read:
                    if (getattr(self.providers[kind], "follow_browser_init_script", "")
                            or getattr(self.providers[kind], "oauth_provider", "")):
                        self._set_page(page)
                        if hasattr(page, "browser"):
                            page.status.setText("正在读取官网关注列表；如出现验证，请在页面内完成")
                    else:
                        self._show_loading(f"读取 {self.providers[kind].label}关注")
                    page._read()
                    return
            else:
                if isinstance(page, BrowserAccountDialog):
                    if not page.guide:
                        page.status.setText("点击「登录并读取关注」复用登录状态或打开官方登录窗口" if self.import_follows else
                                            "点击「打开网页登录」，在独立浏览器完成登录")
                elif getattr(self.providers[kind], "oauth_provider", ""):
                    page.status.setText("点击「读取关注」复用授权或在系统浏览器授权" if self.import_follows else
                                        "点击「开始授权」，在系统浏览器完成登录")
                else:
                    page.status.setText("请在官方页面完成登录，然后点击「读取关注」" if self.import_follows else
                                        "请在官方页面完成登录，然后点击「确认登录」")
            self._set_page(page)
            if isinstance(page, PlatformFollowDialog):
                QTimer.singleShot(0, self, lambda: self._load_platform_login(page))
            if reread:
                page._read()

    def _playback_identity_changed(self, kind):
        if not self.owner._closing:
            self.owner.stream_playback.platform_account_changed(kind)
            self.owner.plugins.emit('account.playback_session_changed', platform=kind)

    def _load_platform_login(self, page):
        if self.page is not page or self._closing_result is not None or not self.isVisible():
            return
        if self.reauthenticate and self.kind == self._reauthenticate_kind:
            self.reauthenticate = False
            page._forget()
        else:
            page.load_login_page()

    def _platform_failed(self, page):
        if self._closing_result is None and self.page.property("loading"):
            self._set_page(page)
            if hasattr(page, "browser"):
                page.browser.load(QUrl(page._login_url))

    def _page_finished(self, result, page=None):
        if self._closing_result is not None:
            super().done(self._closing_result)
            return
        if result != QDialog.Accepted:
            self.reject()
            return
        page = page if page is not None else self.page
        if isinstance(page, FollowImportDialog):
            selected = page.import_rooms() if isinstance(page, LegacyFollowPreview) else page.selected()
            self.rooms = [dict(room) for room in selected if room.get("room_id")]
            if page.folder_changed:
                for room in self.rooms:
                    room.pop("pending_folder_id", None)
            if self.kind == "bilibili" and hasattr(page, "bili_read"):
                read = page.bili_read
                if read.revision not in (None, bili._LOGIN_REVISION) or read.preview:
                    self.reject()
                    return
                pending = [item for item in selected if not item.get("room_id")]
                if pending or read.cache.pending:
                    try:
                        read.cache.confirm(selected, page.folder_id)
                    except (OSError, RuntimeError, ValueError):
                        from PySide6.QtWidgets import QMessageBox
                        QMessageBox.warning(self, "保存失败", "未能保存待识别账号，请检查数据目录后重试。")
                        page.show()
                        return
                    self.pending_count = len(pending)
                for room in self.rooms:
                    room.pop("pending_import", None)
            if self.kind == "douyin" and callable(getattr(self.owner, "_cache_douyin_follows", None)):
                cache = getattr(self.owner, "_douyin_follow_cache", None) or {}
                uid = str(self.owner._accounts.get("douyin", {}).get("uid") or "")
                pending = {room.get("anchor_uid"): room for room in cache.get("pending", [])} if cache.get("uid") == uid else {}
                for room in selected:
                    anchor = room.get("anchor_uid")
                    if room.get("room_id"):
                        pending.pop(anchor, None)
                    else:
                        pending[anchor] = dict(room, pending_folder_id=page.folder_id)
                        self.pending_count += 1
                self.owner._cache_douyin_follows(page.rooms, pending=list(pending.values()))
            self.folder_id = page.folder_id
            self.accept()
            return
        if self.kind != "bilibili" and page.account:
            self.owner._accounts[self.kind] = dict(page.account)
            self.owner._render_account()
        if not self.import_follows:
            self.accept()
        elif self.kind == "bilibili":
            self._load_bili()
        else:
            self._show_rooms(page.rooms)

    def _show_bili_login(self):
        from .login import LoginWindow
        page = LoginWindow(self.owner)
        page.sessionData.connect(self.owner._on_login)
        self._set_page(page)

    def _show_loading(self, title):
        existing = {str(room.get("room_id")) for room in self.owner.sidebar.rooms()}
        page = FollowImportDialog([], existing, self.owner)
        page.setProperty("loading", True)
        page.empty_label.hide()
        page.header.setText(title)
        page.import_button.setEnabled(False)
        for button in page.filter_buttons:
            button.setEnabled(False)
        layout = QVBoxLayout(page.list.viewport())
        layout.setContentsMargins(24, 24, 24, 24)
        layout.addStretch(1)
        status = QLabel("正在加载关注列表…")
        status.setObjectName("AppSubtitle")
        status.setAlignment(Qt.AlignCenter)
        status.setWordWrap(True)
        status.setTextFormat(Qt.PlainText)
        layout.addWidget(status)
        if self.kind == "bilibili":
            self.status = status
            self.bili_progress = SettingsProgressBar()
            self.bili_progress.setAccessibleName("B 站关注读取进度")
            self.bili_progress.setFixedWidth(240)
            self.bili_progress.hide()
            layout.addWidget(self.bili_progress, 0, Qt.AlignHCenter)
            self.verify_button = ActionButton("前往 B 站验证")
            self.verify_button.setObjectName("PrimaryButton")
            self.verify_button.clicked.connect(self._open_bili_verification)
            self.retry_button = ActionButton("重新读取")
            self.retry_button.clicked.connect(self._retry_bili)
            for button in (self.verify_button, self.retry_button):
                button.setAutoDefault(False)
                button.setEnabled(False)
                button.hide()
                layout.addWidget(button, 0, Qt.AlignHCenter)
        layout.addStretch(1)
        self._set_page(page)

    def _open_bili_verification(self):
        if self._verification_dialog is not None or self._closing_result is not None or self.owner._closing:
            return
        if not bili_request_policy.policy.voucher_for(self._bili_verification):
            self.status.setText("验证请求已失效，请手动重新读取关注。")
            return
        try:
            from .bili_verification_dialog import BiliVerificationDialog
        except ImportError:
            self.status.setText("内嵌浏览器不可用，请稍后手动重新读取关注。")
            return
        dialog = BiliVerificationDialog(self._bili_verification, self)
        self._verification_dialog = dialog
        dialog.finished.connect(self._verification_finished)
        dialog.open()
        dialog.client.start()

    def _verification_finished(self, result):
        dialog = self._verification_dialog
        if self.sender() is not dialog:
            return
        self._verification_dialog = None
        if (result != QDialog.Accepted or self._closing_result is not None or self.owner._closing
                or self.kind != "bilibili" or self._bili_loader is not None):
            return
        if (dialog.verified is None or dialog.verified.session != bili.SESSION_DATA
                or dialog.client.verification is not self._bili_verification
                or not bili_request_policy.policy.resume_verified(self._bili_verification)):
            self.status.setText("验证请求已更新，请手动重新读取关注。")
            return
        self._load_bili(verified=dialog.verified, read=self._bili_read)

    def _retry_bili(self):
        if self._verification_dialog is not None:
            return
        if self._closing_result is not None or self.owner._closing or self._bili_loader is not None:
            return
        if self._bili_login_expired:
            self._show_bili_login()
            return
        if self._bili_verification is not None:
            bili_request_policy.policy.resume_verified(self._bili_verification)
        self._load_bili(read=self._bili_read)

    def _load_bili(self, *, verified=None, read=None):
        if read is None:
            self._bili_selection = None
            known = {int(str(r["uid"])): str(r["room_id"]) for r in self.owner.sidebar.rooms()
                     if str(r.get("uid", "")).isascii() and str(r.get("uid", "")).isdigit()
                     and str(r.get("room_id", "")).isascii() and str(r.get("room_id", "")).isdigit()}
            read = (FollowRead(preview=True) if self.read_only_preview else
                    FollowRead(cache=FollowCache.for_user(), known=known))
        self._bili_read = read
        self._bili_verification = None
        self._bili_login_expired = False
        self._show_loading("读取 B 站关注")
        # 切换平台时保留加载页，后台回调只更新 B 站自己的控件。
        self._follow_pages["bilibili"] = self.page
        self._pending_rooms = None
        loader = FollowLoader(self.owner, verified=verified, read=self._bili_read)
        self._bili_loader = loader
        self.owner._follow_loader = loader
        # 其他平台也会占用 _follow_loader，退出时仍需等候后台的 B 站请求。
        running = getattr(self.owner, "_platform_info_running", None)
        if running is not None:
            running.add(loader)
            loader.finished.connect(lambda: running.discard(loader))
        loader.progress.connect(self._bili_progress)
        loader.loaded.connect(self._bili_loaded)
        loader.failed.connect(self._bili_failed)
        loader.verification_required.connect(self._bili_needs_verification)
        loader.login_required.connect(self._bili_needs_login)
        loader.finished.connect(self._bili_finished)
        loader.finished.connect(loader.deleteLater)
        loader.start()

    def _bili_progress(self, message, percent):
        if (self._bili_loader is None or self.sender() is not self._bili_loader
                or self._closing_result is not None or self.owner._closing):
            return
        self.status.setText(message)
        if percent >= 0:
            self.bili_progress.setValue(percent)
        self.bili_progress.setVisible(percent >= 0)

    def _bili_loaded(self, rooms):
        if self._closing_result is None and not self.owner._closing:
            self._pending_rooms = rooms

    def _bili_needs_verification(self, verification):
        if self._closing_result is not None or self.owner._closing:
            return
        self._bili_verification = verification
        self._follow_pages["bilibili"].header.setText("等待网页验证")
        self.status.setText("B 站要求完成网页验证\n请在弹窗内完成验证，通过后将自动重新读取关注。")
        self.verify_button.show()
        self.retry_button.setText("手动重新读取")
        self.retry_button.show()

    def _bili_needs_login(self):
        if self._closing_result is not None or self.owner._closing:
            return
        self._bili_read = None
        self._bili_login_expired = True
        self._follow_pages["bilibili"].header.setText("需要重新登录")
        self.status.setText("B 站登录已失效，请重新登录后读取关注。")
        self.retry_button.setText("重新登录")
        self.retry_button.show()

    def _bili_failed(self, reason):
        if self._closing_result is None and not self.owner._closing:
            self._follow_pages["bilibili"].header.setText("关注读取失败")
            self.status.setText("读取关注失败：" + reason)
            self.retry_button.show()

    def _bili_finished(self):
        if self.owner._follow_loader is self._bili_loader:
            self.owner._follow_loader = None
        self._bili_loader = None
        if self._closing_result is not None or self.owner._closing:
            return
        self.bili_progress.hide()
        self.verify_button.setEnabled(True)
        self.retry_button.setEnabled(True)
        if self.kind == "bilibili":
            self._finish_bili_page()

    def _finish_bili_page(self):
        if self._pending_rooms is not None and self._bili_read.revision not in (None, bili._LOGIN_REVISION):
            self._pending_rooms = None
            self._bili_read = None
            self._bili_failed("B 站账号已切换，请重新读取关注")
        self._follow_pages.pop("bilibili")
        self._update_platform_labels()
        if self._pending_rooms is not None:
            read, self._bili_read = self._bili_read, None
            on_demand = (not read.preview and read.partial in ("HTTP 412", "-412")
                         and any(not item["room_id"] for item in self._pending_rooms))
            if on_demand:
                # Previously saved, unresolved accounts must still be selectable here.
                for item in self._pending_rooms:
                    if not item["room_id"]:
                        item.pop("pending_import", None)
            self._show_rooms(self._pending_rooms)
            page = self.page
            page.bili_read = read
            if self._bili_selection:
                text, folder, label, changed, hidden, sort = self._bili_selection
                page.search_edit.setText(text)
                page.folder_id, page.folder_changed = folder, changed
                page.folder_button.setText(label)
                page.hide_existing.setChecked(hidden)
                page.sort_control.setCurrentIndex(sort)
            if on_demand:
                page.bili_lookup = SelectedFollowLookup(page, self.owner, read)
                page._update_header()
            elif read.partial or read.cache_error:
                count = sum(not item["room_id"] for item in self._pending_rooms)
                message = (f"已识别 {len(self._pending_rooms)-count} 个直播间，{count} 个待识别。可先勾选保存，下次导入优先识别。"
                           if count else "已保留房间，部分直播状态暂不可用。")
                if read.partial:
                    message = f"{read.partial}。{message}"
                if read.cache_error:
                    message += " 无法保存房间缓存，本次结果仍可使用。"
                if count and not read.preview and not read.resumed and read.retry_until:
                    message += " 留在此页，冷却结束后自动继续一次。"
                    timer = QTimer(page)
                    timer.setTimerType(Qt.PreciseTimer)
                    timer.setSingleShot(True)
                    timer.timeout.connect(lambda: self._resume_partial(page, read))
                    delay = max(0, read.retry_until - time.monotonic())
                    timer.start(min(2147483647, int(delay * 1000) + 200))
                notice = QLabel(message, page)
                notice.setObjectName("SettingsHint")
                notice.setWordWrap(True)
                page.layout().insertWidget(1, notice)

    def _resume_partial(self, page, read):
        if (self.page is not page or self._closing_result is not None or self.owner._closing
                or self._bili_loader is not None or read.revision != bili._LOGIN_REVISION
                or not page.isVisible() or time.monotonic() < read.retry_until):
            return
        read.resumed = True
        read.checked = {item["uid"] for item in page.selected()}
        self._bili_selection = (page.search_edit.text(), page.folder_id, page.folder_button.text(),
                                page.folder_changed, page.hide_existing.isChecked(), page.sort_control.currentIndex())
        self._follow_pages.pop("bilibili", None)
        self._load_bili(read=read)

    def _legacy_file_button(self, message):
        button = ActionButton("选择旧版配置文件…")
        button.setAutoDefault(False)
        button.clicked.connect(lambda: self._choose_legacy_file(message))
        return button

    def _show_legacy_source(self):
        page = QWidget()
        page.resize(660, 620)
        layout = QVBoxLayout(page)
        layout.addStretch(1)
        message = QLabel("选择原版 DD 监控室导出的 JSON 文件，然后勾选要添加的主播。")
        message.setObjectName("SettingsHint")
        message.setWordWrap(True)
        message.setAlignment(Qt.AlignCenter)
        layout.addWidget(message)
        layout.addWidget(self._legacy_file_button(message), 0, Qt.AlignHCenter)
        layout.addStretch(1)
        self._set_page(page)

    def _choose_legacy_file(self, message):
        path, _ = QFileDialog.getOpenFileName(self, "选择旧版配置", "", "JSON 文件 (*.json)")
        if not path:
            return
        try:
            entries = read_legacy_follows(path)
        except (OSError, ValueError, RecursionError):
            message.setText("无法读取旧版关注列表。请选择原版 DD 监控室导出的 JSON 文件。")
            return
        if not entries:
            message.setText("这份配置里没有有效的关注房间号。")
            return
        self._follow_pages.pop(_LEGACY_SOURCE, None)
        self._show_rooms(entries)

    def _show_rooms(self, rooms):
        sidebar = self.owner.sidebar
        existing = {str(room.get("room_id")) for room in sidebar.rooms()}
        if self.kind == "douyin":
            cache = getattr(self.owner, "_douyin_follow_cache", None) or {}
            pending = {room.get("anchor_uid"): room for room in cache.get("pending", [])}
            if cache.get("uid") != str(self.owner._accounts.get("douyin", {}).get("uid") or ""):
                pending = {}
            rooms = [{key: value for key, value in room.items() if key != "pending_import"} for room in rooms]
            rooms = [dict(room, pending_import=True,
                          pending_folder_id=pending[room.get("anchor_uid")].get("pending_folder_id", ""))
                     if room.get("anchor_uid") in pending else dict(room) for room in rooms]
            reference = getattr(self.providers.get("douyin"), "follow_account_reference", None)
            if callable(reference):
                existing_accounts = {str(room.get("anchor_uid")): room for room in self.owner.sidebar.rooms()
                                     if room.get("platform") == "douyin" and room.get("anchor_uid")}
                converted = []
                for room in rooms:
                    saved = existing_accounts.get(str(room.get("anchor_uid")))
                    if saved is not None:
                        room = dict(room, room_id=saved["room_id"],
                                    follow_account_ref=saved.get("follow_account_ref", False))
                    if not room.get("room_id") or room.get("follow_account_ref"):
                        room = reference(room)
                    if saved is None and room.get("resolved_room_id") in existing:
                        room = dict(room, room_id=room["resolved_room_id"], follow_account_ref=False)
                    converted.append(room)
                rooms = converted
        sidebar_avatars = {str(item.room['room_id']): (item.thumb.face_pixmap(), item.room.get('face'))
                           for item in getattr(sidebar, 'items', tuple)()}
        if self.kind == _LEGACY_SOURCE:
            page = LegacyFollowPreview(rooms, self.owner, sidebar_avatars)
            page.secondary_actions.addWidget(self._legacy_file_button(page.status))
            page.secondary_actions.addWidget(page.status, 1)
            page.secondary_actions.addWidget(page.retry)
        elif self.kind == "youtube" and callable(getattr(self.providers.get(self.kind), "rooms_status", None)):
            page = YouTubeFollowPreview(rooms, existing, self.owner, self.providers[self.kind], sidebar_avatars)
        else:
            page = FollowImportDialog(rooms, existing, self.owner, folders=sidebar.folder_state(),
                                      folder_creator=sidebar.create_folder, room_menu=self.kind == "douyin",
                                      sidebar_avatars=sidebar_avatars)
        if self.kind in ("douyin", "youtube", "twitch"):
            page.reread_button = self.import_bar.refresh
        if self.kind == "douyin":
            uid = self.owner._accounts.get(self.kind, {}).get("uid")
            if uid:
                cache_follows = getattr(self.owner, "_cache_douyin_follows", None)
                if callable(cache_follows):
                    cache_follows(rooms)
                else:
                    self.owner._douyin_follow_cache = {"uid": str(uid), "rooms": deepcopy(rooms)}
            page.platform_notice = QLabel("部分账号资料暂不完整，可先勾选，稍后继续识别。", page)
            page.platform_notice.setObjectName("SettingsHint")
            page.platform_notice.setWordWrap(True)
            page.platform_notice.setToolTip("受抖音网页接口及访问验证限制，部分未开播账号资料暂时无法获取；按账号导入后随后台刷新继续查询。")
            page.layout().insertWidget(1, page.platform_notice)
        page.finished.connect(self._page_finished)
        self._follow_pages[self.kind] = page
        page.avatarRequested.connect(lambda faces: self.owner._start_avatar_loader(faces, page.set_avatar))
        if self.kind == "douyin" and callable(getattr(self.providers.get("douyin"), "resolve_follow_account", None)):
            page._resolve_cursor = 0
            page.resolve_status = QLabel("列表已读取，可勾选导入。", page)
            if not callable(getattr(self.providers["douyin"], "follow_account_reference", None)):
                page.resolve_status.setText("待识别账号仅保存选择，取得房间号前不会加入关注栏；更新插件可直接按账号导入。")
            page.resolve_status.setObjectName("SettingsHint")
            page.resolve_status.setWordWrap(True)
            page.layout().insertWidget(2, page.resolve_status)
            page.resolve_status.setVisible(not callable(getattr(self.providers["douyin"], "follow_account_reference", None)))
            page.resolve_button = ActionButton("补充识别", page)
            page.resolve_button.setAutoDefault(False)
            page.resolve_button.clicked.connect(lambda: self._resolve_accounts(page))
            page.secondary_actions.addWidget(page.resolve_button)
            page.secondary_actions.addStretch(1)
        self._set_page(page)
        page.request_visible_avatars()
        if isinstance(page, LegacyFollowPreview):
            page.start_lookup()
        # 打开磁盘缓存不触发网络；新读取的列表才自动补充。
        if hasattr(page, "resolve_button") and "douyin" in self._platform_pages:
            self._resolve_accounts(page)

    def _resolve_accounts(self, page):
        if self._account_resolver is not None:
            self._account_resolver.requestInterruption()
            page.resolve_button.setText("正在停止…")
            page.resolve_button.setEnabled(False)
            return
        start = page._resolve_cursor if page._resolve_cursor < len(page.rooms) else 0
        worker = FollowAccountResolver(self.providers["douyin"], page.rooms, self.owner, start_index=start)
        self._account_resolver = worker
        running = getattr(self.owner, "_platform_info_running", None)
        if running is not None:
            running.add(worker)
        page.resolve_button.setText("停止识别")
        page.resolve_status.setText(f"正在识别直播间：已处理 {start}/{len(page.rooms)} 个关注。")
        page.resolve_status.show()
        def update(account):
            if (self._account_resolver is not worker or worker.isInterruptionRequested()
                    or self._closing_result is not None or getattr(self.owner, "_closing", False)):
                return
            page.update_account(account)
            cache = getattr(self.owner, "_cache_douyin_follows", None)
            if callable(cache):
                cache(page.rooms)
        def progress(current, total):
            if self._account_resolver is worker and self._closing_result is None:
                page.resolve_status.setText(f"正在识别直播间：已处理 {current}/{total} 个关注，"
                                            "已识别的直播间可随时勾选导入。")
        def finished():
            if running is not None:
                running.discard(worker)
            if self._account_resolver is worker:
                self._account_resolver = None
                page._resolve_cursor = worker.next_index
                page.resolve_button.setEnabled(True)
                page.resolve_button.setText("继续识别" if worker.next_index < len(page.rooms) else "补充识别")
                state = "识别已停止" if worker.isInterruptionRequested() else "识别完成"
                pending = sum(not room.get("room_id") or (bool(room.get("follow_account_ref")) and
                              not room.get("resolved_room_id")) for room in page.rooms)
                unknown = sum(bool(room.get("room_id")) and room.get("live_known") is False for room in page.rooms)
                page.resolve_status.hide()
                print(f"[抖音关注识别] 状态={state} 已处理={worker.next_index}/{len(page.rooms)} "
                      f"待识别={pending} 状态未知={unknown} 失败={worker.failures}")
        worker.progress.connect(progress)
        worker.updated.connect(update)
        worker.finished.connect(finished)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def done(self, result):
        if self._closing_result is not None:
            return
        self._closing_result = result
        self._bili_read = None
        if self._bili_loader is not None:
            self._bili_loader.requestInterruption()
        if self._verification_dialog is not None:
            self._verification_dialog.reject()
        legacy = self._follow_pages.get(_LEGACY_SOURCE)
        if legacy is not None:
            legacy.stop_lookup()
        if self._account_resolver is not None:
            self._account_resolver.requestInterruption()
            self._account_resolver = None
        self._busy(True)
        platform_page = self._platform_pages.get(self.kind)
        if platform_page is not None and platform_page._worker is not None:
            platform_page.reject()
            return
        if isinstance(self.page, QDialog) and not self.page.isHidden():
            self.page.reject()
            # 平台请求取消后，子窗口的 finished 信号再结束主窗口。
            return
        super().done(result)
