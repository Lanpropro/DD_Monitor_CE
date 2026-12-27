"""One transient, read-only help session owned by the main window."""
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QCursor, QWindow
from PySide6.QtWidgets import (QAbstractButton, QAbstractScrollArea, QApplication, QScrollBar,
                               QTabBar, QToolTip, QWidget)
from shiboken6 import isValid

from . import explore_panels, explore_targets
from .explore_ui import ExploreBar, ExploreBubble, ExploreOutline
from .guide_content import articles
from .settings_pages import PAGE_INDEX
from .shortcut_actions import DEFAULT_SHORTCUTS
from .tile_widgets import Tile


def _inside(widget, point):
    return widget is not None and isValid(widget) and widget.isVisible() and widget.rect().contains(
        widget.mapFromGlobal(point))


def _ancestor(widget, cls):
    while widget is not None:
        if isinstance(widget, cls):
            return widget
        if widget.isWindow():
            break
        widget = widget.parentWidget()


def _bounds(widget):
    return QRect(widget.mapToGlobal(QPoint()), widget.size())


class Exploration(QObject):
    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.bar = ExploreBar(host)
        self.bubble = ExploreBubble(host)
        self.outline = ExploreOutline(host)
        self.settings = self.panel = self.revealed = None
        self.target = self.position = self.removal_state = None
        self.rect = QRect()
        self.pending = QTimer(self, singleShot=True, interval=200)
        self.pending.timeout.connect(self._explain)
        self.bridge = QTimer(self, singleShot=True, interval=140)
        self.bridge.timeout.connect(self._resume_hover)
        self.watch = QTimer(self, interval=40)
        self.watch.timeout.connect(self._poll)
        self.bar.exitRequested.connect(self.stop)
        self.bar.settingsRequested.connect(self.browse)
        self.bubble.detailRequested.connect(self._detail)
        self.preview_enabled = host.hover_preview.enabled

    def start(self):
        if (QApplication.activeModalWidget() or QApplication.activePopupWidget()
                or QApplication.overrideCursor() is not None
                or self.host.sidebar.drag_session.active or self.host._fullscreen_tile is not None):
            self.host._show_notice('请先结束当前操作、关闭弹窗或退出全屏，再进入自由探索。')
            self.stop()
            return
        self.host.hover_preview.cancel()
        self.host.hover_preview.enabled = False
        QToolTip.hideText()
        app = QApplication.instance()
        app.installEventFilter(self)
        app.setOverrideCursor(Qt.WhatsThisCursor)
        self.cursor_set = True
        self.bar.show()
        self._poll()
        self.watch.start()

    def stop(self):
        if self.host.exploration is not self:
            return
        self.host.exploration = None
        self.watch.stop()
        self.pending.stop()
        app = QApplication.instance()
        app.removeEventFilter(self)
        if getattr(self, 'cursor_set', False):
            app.restoreOverrideCursor()
        self.close_panel()
        for widget in (self.settings, self.bubble, self.outline, self.bar):
            if widget is not None and isValid(widget):
                widget.hide()
                widget.deleteLater()
        self.host.hover_preview.enabled = self.preview_enabled
        self.deleteLater()

    def close_panel(self):
        self._reveal_controls(None)
        panel, self.panel = self.panel, None
        if panel is not None and isValid(panel):
            panel.setAttribute(Qt.WA_NoMouseReplay)
            if panel is self.host.wall_replay.dialog:
                panel.reject()
            elif panel.testAttribute(Qt.WA_DeleteOnClose):
                panel.close()
            else:
                panel.hide()
        if self.removal_state is not None:
            removal = self.host.wall_removal
            removal.selected, removal.seen = self.removal_state
            self.removal_state = None
        self._clear()

    def browse(self, page='general', article=''):
        self.close_panel()
        if self.settings is None:
            self.settings = explore_panels.settings_preview(self.host)
        dialog = self.settings
        dialog.nav.setCurrentRow(PAGE_INDEX[page])
        dialog.stack.finish_transition()
        if article:
            dialog.stack.currentWidget()._open('article', article)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        self.bar.raise_()
        QApplication.instance().installEventFilter(self)

    def _detail(self):
        if self.target and self.target[3] in articles():
            self.browse('guide', self.target[3])

    def _clear(self):
        self.pending.stop()
        self.bridge.stop()
        self.target = None
        self.outline.hide()
        self.bubble.hide()

    def _reveal_controls(self, tile):
        # The normal idle timer deliberately ignores an override cursor.
        if self.revealed is not None and self.revealed is not tile:
            if isValid(self.revealed):
                self.revealed.set_controls_visible(False)
            self.revealed = None
        if tile is not None and not tile._overlay_visible and not tile.property('pictureInPicture'):
            self.revealed = tile
            tile.set_controls_visible(True)

    def _poll(self):
        point = QCursor.pos()
        if self.target and (not isValid(self.target[0]) or not self.target[0].isVisible()):
            self._clear()
            self.position = None
        if point == self.position:
            return
        self.position = point
        widget = QApplication.widgetAt(point)
        if widget is self.host or widget is None:
            # On Windows the video output is a native child, not a QWidget.
            if _inside(self.host.wall, point) and self.host.isActiveWindow():
                widget = self.host.wall.childAt(self.host.wall.mapFromGlobal(point)) or self.host.wall
        self.inspect(widget, point, moving=True)

    def _resume_hover(self):
        point = QCursor.pos()
        self.inspect(QApplication.widgetAt(point), point)

    def inspect(self, widget, point, *, moving=False):
        if not self.bar.isVisible():
            return
        if _inside(self.bubble, point):
            self.bridge.stop()
            return
        # Permit crossing a small gap when the exit bar displaces the bubble.
        if (moving and self.bubble.isVisible() and not self.rect.contains(point)
                and self.bubble.geometry().adjusted(-32, -32, 32, 32).contains(point)):
            if not self.bridge.isActive():
                self.bridge.start()
            return
        self.bridge.stop()
        tile = _ancestor(widget, Tile)
        if tile is None and widget:
            tile = next((t for t in self.host.wall.tiles if widget.window() in (t.bottom, t.controls)), None)
        self._reveal_controls(tile)
        if not widget or widget.window() in (self.bar, self.outline, self.bubble):
            self._clear()
            return
        if isinstance(widget.window(), explore_panels.ReadMenu):
            info = widget.window().describe(widget)
        else:
            info = explore_targets.describe(self.host, widget, point)
        if not info:
            self._clear()
            return
        anchor = info[0]
        rect = _bounds(anchor)
        if self.settings and anchor is self.settings.nav:
            nav = self.settings.nav
            index = nav.indexAt(nav.viewport().mapFromGlobal(point))
            rect = nav.visualRect(index).translated(nav.viewport().mapToGlobal(QPoint()))
        if info == self.target and rect == self.rect:
            return
        self.target, self.rect = info, rect
        self.bubble.hide()
        self.outline.frame(rect)
        self.pending.start()

    def _explain(self):
        if not self.target or not isValid(self.target[0]) or not self.target[0].isVisible():
            self._clear()
            return
        anchor, title, body, article, keys = self.target
        bindings = [self.host.shortcuts.get(key, DEFAULT_SHORTCUTS.get(key)) or '已禁用' for key in keys]
        navigable = self._route(anchor) or self._is_tab(anchor)
        self.bubble.show_tip(self.rect, title, body, bindings, bool(navigable),
                             article in articles(), self.bar.frameGeometry())

    def _is_tab(self, widget):
        if self.panel and isValid(self.panel) and widget.window() is self.panel:
            tabs = getattr(self.panel, 'tabs', None)
            return hasattr(tabs, 'buttons') and widget in tabs.buttons.values()
        return False

    def _route(self, widget):
        bar = self.host.sidebar
        nav = bar.navigation
        controls = bar.workspace_controls
        if widget is bar.settings_button:
            return 'settings'
        if widget is controls.store_button:
            return 'plugins'
        if widget is nav.monitor_menu.settings_button:
            return 'streamers'
        if widget is controls.launcher:
            return 'functions'
        if widget is nav.monitor_button:
            return 'monitor'
        if widget is bar.layout_button:
            return 'layout'
        if widget is bar.wall_settings_button:
            return 'global'
        if widget is bar.clear_wall_button:
            return 'clear'
        if widget is bar.replay_button:
            return 'replay'
        if widget in (nav.add_button, nav.collapsed_add_button, nav.manage_button,
                      bar.notification_button, bar.picture_in_picture_button):
            return 'menu'
        if self.settings and widget.window() is self.settings:
            from .settings_navigation import HelpButton
            if (widget in (self.settings.nav, self.settings.navigation.rail_button)
                    or isinstance(widget, (HelpButton, QTabBar)) or widget.property('settingsLink')):
                return 'category'
        if any(getattr(t, '_capture_mode', '') == 'combined' and widget is t.recording_button
               for t in self.host.wall.tiles):
            return 'capture'

    def _open_panel(self, route, button):
        host, bar = self.host, self.host.sidebar
        self.close_panel()
        if route == 'functions':
            bar.workspace_controls.toggle_popup()
            self.panel = bar.workspace_controls.popup
        elif route == 'monitor':
            self.panel = bar.navigation.monitor_menu
            self.panel._toggle(True)
        elif route == 'global':
            host.wall_quick_settings.open()
            self.panel = host.wall_quick_settings.menu
        elif route == 'clear':
            removal = host.wall_removal
            self.removal_state = removal.selected, getattr(removal, 'seen', None)
            removal.toggle_menu()
            self.panel = host.wall_removal.menu
        elif route == 'replay':
            if host.wall_replay.dialog is not None:
                return
            host.wall_replay.choose()
            self.panel = host.wall_replay.dialog
        elif route == 'layout':
            self.panel = explore_panels.layout_preview(host)
        elif route == 'menu':
            title, choices = explore_panels.sidebar_choices(bar)[button]
            self.panel = explore_panels.show_at(explore_panels.ReadMenu(host, title, choices), button)
        elif route == 'capture':
            choices = [('● REC   完整录制', 'manual-record'), ('■ IR   即时回放', 'save-replay')]
            self.panel = explore_panels.show_at(explore_panels.ReadMenu(host, '录制与即时回放', choices), button)
        elif route == 'context':
            choices = explore_panels.tile_actions(host)
            self.panel = explore_panels.show_at(explore_panels.ReadMenu(host, '画面菜单', choices), button)
        else:
            self.browse({'settings': 'general', 'streamers': 'streamer_defaults', 'plugins': 'plugins'}[route])
        # Some native flyouts install their own application filters on show.
        QApplication.instance().installEventFilter(self)

    def _settings_click(self, widget, point):
        from .settings_guide import GuideEntry
        from .settings_navigation import HelpButton
        dialog = self.settings
        button = _ancestor(widget, QAbstractButton)
        if button is dialog.window_header.close_button:
            self._clear()
            dialog.hide()
            self.host.activateWindow()
        elif button is dialog.navigation.rail_button:
            dialog.navigation.toggle()
        elif isinstance(button, HelpButton):
            self.browse('guide')
        elif widget is dialog.nav.viewport():
            index = dialog.nav.indexAt(widget.mapFromGlobal(point))
            if index.isValid():
                self._clear()
                dialog.nav.setCurrentRow(index.row())
                dialog.stack.finish_transition()
        elif isinstance(widget, QTabBar):
            index = widget.tabAt(widget.mapFromGlobal(point))
            if index >= 0:
                widget.setCurrentIndex(index)
        elif button and button.property('settingsLink'):
            dialog.navigationRequested.emit(*button.property('settingsLink'))
        elif dialog.nav.currentRow() == PAGE_INDEX['guide']:
            page = dialog.stack.currentWidget()
            if widget is page.search:
                self._clear()
                page.search.setFocus(Qt.MouseFocusReason)
                page.search.setCursorPosition(page.search.cursorPositionAt(widget.mapFromGlobal(point)))
            elif page.search.isAncestorOf(widget) and button:
                page.search.clear()
            elif not button:
                return False
            elif page.view[0] == 'article' and button is page.launch_tour:
                self.stop()
                self.host.settings_control.replay_guide('overview')
            elif isinstance(button, GuideEntry) or button.property('guideNavigation'):
                self._clear()
                button.click()
            else:
                return False
        else:
            return False
        return True

    def _press(self, widget, event):
        point = event.globalPosition().toPoint()
        left = event.button() == Qt.LeftButton
        # A Qt.Popup can grab a click intended for the non-activating help tools.
        for tool in (self.bar, self.bubble):
            if _inside(tool, point):
                button = _ancestor(tool.childAt(tool.mapFromGlobal(point)), QAbstractButton)
                if button and left:
                    button.click()
                return
        if self.panel and isValid(self.panel) and self.panel.isVisible() and not _inside(self.panel, point):
            self.close_panel()
            return
        if not self.bar.isVisible():
            return
        if self.settings and widget.window() is self.settings and left and self._settings_click(widget, point):
            return
        if left and self.panel and isValid(self.panel) and widget.window() is self.panel:
            button = _ancestor(widget, QAbstractButton)
            titlebar = getattr(self.panel, 'titlebar', None)
            if button and (getattr(button, 'kind', '') == 'close'
                           or button is getattr(titlebar, 'close_button', None)):
                self.close_panel()
                return
        if left and self._is_tab(widget):
            self._clear()
            widget.click()
            return
        if event.button() == Qt.RightButton and _inside(self.host.wall, point) and widget.window() is self.host:
            self._open_panel('context', widget)
            return
        self.inspect(widget, point)
        if self.target:
            route = self._route(self.target[0])
            if left and route and route != 'category':
                self._open_panel(route, self.target[0])
            else:
                self.pending.stop()
                self._explain()
                self.bubble.emphasize()

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.ApplicationStateChange:
            if QApplication.applicationState() == Qt.ApplicationActive:
                self.bar.show()
                self.watch.start()
            else:
                self.watch.stop()
                self.close_panel()
                self.bar.hide()
            self.position = None
            return False
        if watched is self.host:
            if kind in (QEvent.Close, QEvent.Hide) or (kind == QEvent.WindowStateChange and self.host.isMinimized()):
                self.stop()
                return False
            if kind in (QEvent.Move, QEvent.Resize):
                self.bar.place()
                self._clear()
        if kind == QEvent.ShowToParent and isinstance(watched, QWidget) and watched.isWindow():
            if watched.isModal() and watched is not self.settings:
                self.stop()
            elif watched not in (self.bar, self.bubble, self.outline):
                QApplication.instance().installEventFilter(self)
            return False
        if kind == QEvent.Shortcut:
            return True
        if not isinstance(watched, (QWidget, QWindow)):
            return False
        if kind in (QEvent.KeyPress, QEvent.InputMethod) and self.settings and self.settings.isVisible():
            dialog = self.settings
            if dialog.nav.currentRow() == PAGE_INDEX['guide']:
                search = dialog.stack.currentWidget().search
                if watched is search or (isinstance(watched, QWindow) and search.hasFocus()):
                    # Keep text input inside the tutorial search, away from application shortcuts.
                    if kind == QEvent.InputMethod:
                        search.inputMethodEvent(event)
                        return True
                    if event.key() != Qt.Key_Escape:
                        search.keyPressEvent(event)
                        return True
        if kind in (QEvent.KeyPress, QEvent.KeyRelease, QEvent.ShortcutOverride):
            event.accept()
            if kind == QEvent.KeyPress and event.key() == Qt.Key_Escape and not event.isAutoRepeat():
                self.stop()
            return True
        if not isinstance(watched, QWidget) or watched.window() in (self.bar, self.bubble, self.outline):
            return False
        if isinstance(watched, QScrollBar) and _ancestor(watched, QAbstractScrollArea):
            if kind == QEvent.MouseMove or (kind in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease)
                                           and event.button() == Qt.LeftButton):
                return False
        if kind in (QEvent.DragEnter, QEvent.DragMove, QEvent.Drop, QEvent.DragLeave):
            event.ignore()
            return True
        if kind == QEvent.Wheel:
            area = _ancestor(watched, QAbstractScrollArea)
            if area is not None and not event.modifiers():
                scroll = area.verticalScrollBar()
                delta = event.pixelDelta().y() or event.angleDelta().y() * scroll.singleStep() // 40
                scroll.setValue(scroll.value() - delta)
                self._clear()
                self.position = None
            event.accept()
            return True
        if kind in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick):
            if kind == QEvent.MouseButtonPress:
                self._press(watched, event)
            event.accept()
            return True
        if kind == QEvent.MouseMove and not event.buttons():
            point = event.globalPosition().toPoint()
            if point != self.position:
                self.position = point
                self.inspect(watched.childAt(watched.mapFromGlobal(point)) or watched, point, moving=True)
            return False
        return kind in (QEvent.MouseMove, QEvent.ContextMenu, QEvent.ToolTip, QEvent.InputMethod,
                        QEvent.TouchBegin, QEvent.TouchUpdate, QEvent.TouchEnd, QEvent.Gesture,
                        QEvent.TabletPress, QEvent.TabletMove, QEvent.TabletRelease, QEvent.NativeGesture)
