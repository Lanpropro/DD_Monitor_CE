"""Shared trigger, sizing and drag handling for the two danmaku panel drawers."""
from PySide6.QtCore import QEasingCurve, QEvent, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QPushButton, QVBoxLayout

from . import motion, motion_profile, theme
from .super_chat_layout import readable_text_color


class DrawerDragButton(QPushButton):
    dragged = Signal(int)
    dragFinished = Signal(bool)
    resizeRequested = Signal(int)

    def __init__(self, parent, *, handle=False):
        super().__init__(parent)
        self.handle = handle
        self._origin = None
        self._dragging = False
        self.setCursor(Qt.SizeVerCursor)
        self.setAutoDefault(False)
        self.setFocusPolicy(Qt.StrongFocus)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._origin = event.globalPosition().y()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._origin is None:
            return super().mouseMoveEvent(event)
        offset = round(event.globalPosition().y() - self._origin)
        if self._dragging or abs(offset) >= QApplication.startDragDistance():
            self._dragging = True
            self.dragged.emit(offset)
        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._dragging:
            self.dragged.emit(round(event.globalPosition().y() - self._origin))
            self._finish(True)
            event.accept()
            return
        if event.button() == Qt.LeftButton:
            self._origin = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if self.handle and event.button() == Qt.LeftButton:
            self._origin = None
            self.setDown(False)
            self.resizeRequested.emit(0)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def _finish(self, accepted):
        dragged = self._dragging
        self._origin, self._dragging = None, False
        if dragged:
            self.setDown(False)
            self.dragFinished.emit(accepted)

    def event(self, event):
        if event.type() == QEvent.UngrabMouse:
            self._finish(False)
        return super().event(event)

    def keyPressEvent(self, event):
        key = event.key()
        if self.handle and key in (Qt.Key_Up, Qt.Key_Down, Qt.Key_Home, Qt.Key_Escape):
            self.resizeRequested.emit({Qt.Key_Up: -24, Qt.Key_Down: 24}.get(key, 0))
            event.accept()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.handle or self.text():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(theme.qcolor(theme.TEXT3), 1.5, Qt.SolidLine, Qt.RoundCap))
        center = self.rect().center()
        painter.drawLine(center.x() - 14, center.y(), center.x() + 14, center.y())


class PanelDrawer(QFrame):
    modeChanged = Signal(bool)
    SNAP_HEIGHT = 70

    def __init__(self, panel, header, name, title):
        super().__init__(panel)
        self.setObjectName(name + 'Drawer')
        self.panel = panel
        self._open = False
        self._preferred_height = 320
        self._drag_origin = None
        self._floating_glass = False
        self.trigger = DrawerDragButton(header)
        self.trigger.setObjectName(name + 'Trigger')
        self.trigger.setFixedSize(24, 24)
        self.trigger.setText(title)
        self.trigger.clicked.connect(self.toggle)

        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        self.handle = DrawerDragButton(self, handle=True)
        self.handle.setObjectName(name + 'Resize')
        self.handle.setFixedHeight(23)
        self.handle.setToolTip('上拖到顶或双击可收起。方向键调整高度，Home 收回。')
        self.handle.setAccessibleName(f'调整 {title} 抽屉高度，双击收起')
        self.handle.resizeRequested.connect(self._keyboard_resize)
        self.handle_row = QHBoxLayout()
        self.handle_row.setContentsMargins(8, 2, 8, 6)
        self.handle_row.addWidget(self.handle)
        box.addLayout(self.handle_row)
        for button in (self.trigger, self.handle):
            button.dragged.connect(self._drag)
            button.dragFinished.connect(self._finish_drag)

        self._snap = QVariantAnimation(self, duration=motion_profile.value('drawer'),
                                        easingCurve=motion_profile.curve('drawer', QEasingCurve.OutCubic))
        self._snap.setEndValue(0)
        self._snap.valueChanged.connect(self._set_height)
        self._snap.finished.connect(lambda: self._set_height(0))
        theme.signals().changed.connect(self._theme_changed)
        self.trigger.hide()
        self.hide()

    @property
    def opened(self):
        return self._open

    def _max_height(self):
        bar = self.panel.composer_bar
        usable = self.panel.height() - self.panel.header.height() - (0 if bar.isHidden() else bar.height())
        return max(0, usable - min(120, max(0, usable // 3)))

    def _snap_height(self):
        return max(self.handle_row.minimumSize().height(), min(self.SNAP_HEIGHT, self._max_height() // 2))

    def geometry_changed(self):
        maximum = self._max_height()
        if self.opened and (maximum < 46 or self.height() > maximum):
            self._set_height(maximum if maximum >= 46 else 0)
        self._sync_trigger()

    def toggle(self):
        self._snap.stop()
        self._set_height(0 if self.opened else self._preferred_height)

    def _set_height(self, requested):
        height = min(self._max_height(), max(0, int(requested)))
        opened = bool(height)
        previous, self._open = self._open, opened
        focus = QApplication.focusWidget()
        if previous and not opened and focus is not None and self.isAncestorOf(focus):
            self.trigger.setFocus()
        if opened:
            self.setFixedHeight(height)
        self.setVisible(opened)
        if previous != opened:
            self.trigger.setProperty('expanded', opened)
            self.trigger.style().unpolish(self.trigger)
            self.trigger.style().polish(self.trigger)
            self._sync_trigger()
            if opened:
                self._render()
            self.modeChanged.emit(opened)

    def _drag(self, offset):
        if self._drag_origin is None:
            self._snap.stop()
            self._drag_origin = self.height() if self.opened else 0
        requested = self._drag_origin + offset
        if requested <= 0:
            self._drag_origin = None
            self.handle.setText('')
            if self.opened:
                self._set_height(0)
            return
        height = max(self.handle_row.minimumSize().height(), requested)
        self.handle.setText('松开收回' if height <= self._snap_height() else '')
        self._set_height(height)

    def _finish_drag(self, accepted):
        initial, self._drag_origin = self._drag_origin, None
        self.handle.setText('')
        if not accepted:
            self._set_height(initial or 0)
        elif self.opened and self.height() <= self._snap_height():
            if motion.enabled():
                self._snap.setStartValue(self.height())
                self._snap.start()
            else:
                self._set_height(0)
        elif self.opened:
            self._preferred_height = self.height()

    def _keyboard_resize(self, offset):
        self._snap.stop()
        height = self.height() + offset
        if not offset or height <= self._snap_height():
            self._set_height(0)
        else:
            self._set_height(height)
            self._preferred_height = self.height()

    def set_floating_glass(self, enabled):
        if enabled == self._floating_glass:
            return
        self._floating_glass = enabled
        self._refresh_surface()

    def _theme_changed(self):
        # A new window applies its theme before the old one's deferred deletion.
        if not getattr(self.window(), '_closing', False):
            self._refresh_style()

    def _refresh_style(self):
        selector = self.trigger.objectName()
        ink = readable_text_color(theme.ACCENT).name()
        self.trigger.setStyleSheet(f'#{selector} {{background:transparent;color:{theme.TEXT1};'
                                   f'border:1px solid transparent;border-radius:{theme.RADIUS_MD}px;'
                                   f'font-size:13px;font-weight:700;padding:0;outline:none}}'
                                   f'#{selector}:hover {{background:{theme.CONTENT_HOVER};border-color:{theme.ACCENT}}}'
                                   f'#{selector}[expanded="true"] {{background:{theme.ACCENT};color:{ink}}}'
                                   f'#{selector}:focus {{border-color:{theme.ACCENT}}}')
        self._refresh_surface()

    def _refresh_surface(self):
        background = 'transparent' if self._floating_glass else theme.ELEVATED
        drawer, handle = self.objectName(), self.handle.objectName()
        self.setStyleSheet(f'#{drawer} {{background:{background}}}'
                           f'#{drawer} QLabel {{color:{theme.TEXT1}}}'
                           f'#{drawer} QScrollArea {{background:{background}}}'
                           f'#{handle} {{background:{theme.CONTENT_HOVER};color:{theme.TEXT2};'
                           f'border:1px solid {theme.BORDER_STRONG};border-radius:{theme.RADIUS_MD}px;'
                           f'font-size:11px;padding:0}}'
                           f'#{handle}:hover, #{handle}:focus {{background:{theme.ACCENT_SOFT};'
                           f'border-color:{theme.ACCENT}}}')
