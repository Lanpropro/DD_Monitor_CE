"""Frameless settings shell and its draggable, accessible window header."""
from PySide6.QtCore import QEvent, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from . import theme
from .corner_geometry import continuous_path
from .panel_resize import WindowResize
from .settings_backdrop import apply_blur, apply_frame
from .settings_material_paint import glass_control_tint


class SettingsCloseButton(QAbstractButton):
    def __init__(self, parent):
        super().__init__(parent)
        self.flat = False
        self.setFixedSize(34, 34)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName('关闭设置')
        self.setToolTip('关闭设置（修改自动保存）')
        self.setCursor(Qt.PointingHandCursor)
        self.setProperty('customControlSurface', True)

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.flat:
            focused = self.hasFocus() and self.window().testAttribute(Qt.WA_KeyboardFocusChange)
            painter.setPen(QPen(theme.qcolor(theme.ACCENT), 1) if focused else Qt.NoPen)
            if self.isDown() or self.underMouse():
                painter.setBrush(theme.qcolor(theme.ACCENT_SOFT if self.isDown() else theme.CONTENT_HOVER))
            painter.drawRoundedRect(rect, theme.RADIUS_MD, theme.RADIUS_MD)
        else:
            painter.setBrush(theme.qcolor(theme.ACCENT if self.isDown() else
                                          theme.CONTENT_HOVER if self.underMouse() else theme.CONTENT))
            painter.setPen(QPen(theme.qcolor(theme.ACCENT if self.hasFocus() else theme.BORDER_STRONG), 1))
            if not self.isDown():
                painter.setBrush(glass_control_tint(self, hovered=self.underMouse()) or painter.brush())
            painter.drawEllipse(rect)
        painter.setPen(QPen(theme.qcolor(theme.TEXT1), 1.6, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(12, 12, 22, 22)
        painter.drawLine(22, 12, 12, 22)


class SettingsTitleBar(QWidget):
    def __init__(self, window, *, close_action=None):
        super().__init__(window)
        self.setMinimumHeight(52)
        self._chrome_resize = None
        self.row = QHBoxLayout(self)
        # Keep the close button's hit area clear of the vertical scrollbars below.
        self.row.setContentsMargins(20, 6, 40, 6)
        self.row.setSpacing(14)
        self.breadcrumb = QLabel('设置', self)
        self.breadcrumb.setObjectName('SettingsBreadcrumb')
        self.row.addWidget(self.breadcrumb)
        self.row.addStretch(1)
        self.close_button = SettingsCloseButton(self)
        self.close_button.clicked.connect(close_action if close_action is not None else window.reject)
        self.row.addWidget(self.close_button)

    def showEvent(self, event):
        # Let controls acquire their own cursors during polish before inheriting ours.
        self.setCursor(Qt.SizeAllCursor)
        if self._chrome_resize is None and self.window().property('appWindowChrome'):
            self._chrome_resize = WindowResize(self.window(), chrome=True)
        super().showEvent(event)

    def set_search(self, search):
        search.setProperty('inSettingsHeader', True)
        search.setPlaceholderText('搜索设置')
        search.setMinimumWidth(120)
        search.setMaximumWidth(320)
        self.row.insertWidget(self.row.count() - 1, search, 1)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.window().windowHandle() is not None:
            if self.window().windowHandle().startSystemMove():
                event.accept()
                return
        super().mousePressEvent(event)


class SettingsWindow(QDialog):
    occlusionChanged = Signal()
    aboutToFinish = Signal()
    PORTRAIT_WIDTH = 840
    SINGLE_COLUMN_WIDTH = 1040
    DEFAULT_WIDTH = 1200
    DEFAULT_HEIGHT = 800

    def __init__(self, parent=None):
        super().__init__(parent, Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setProperty('settingsGlassWindow', True)
        self.setProperty('appearanceLight', theme.is_light())
        self.setProperty('customControlSurface', True)
        self._host_work_area = None
        self._layout_restore_width = None
        self._native_corners = False
        self._native_glass = False
        from .settings_focus import SettingsInputFocus
        self.input_focus = SettingsInputFocus(self)
        WindowResize(self)
        self.window_header = SettingsTitleBar(self)
        self.body_layout = QHBoxLayout()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 6, 8, 8)
        outer.setSpacing(0)
        outer.addWidget(self.window_header)
        outer.addLayout(self.body_layout, 1)
        theme.signals().changed.connect(self._sync_frame)

    def event(self, event):
        result = super().event(event)
        if event.type() in (QEvent.Show, QEvent.Hide, QEvent.Move, QEvent.Resize, QEvent.WindowStateChange):
            self.occlusionChanged.emit()
        return result

    def done(self, result):
        self.aboutToFinish.emit()
        super().done(result)

    def _sync_frame(self):
        if self.isVisible():
            self._native_corners = apply_frame(self, theme.is_light())
            self._native_glass = apply_blur(self, self.property('settings_glass_enabled'))
            from .settings_material_paint import sync_text_contrast
            sync_text_contrast(self)
        self.update()

    def set_material(self, values):
        from .settings_material import apply_properties
        previous = self.property('settings_card_layout')
        if apply_properties(self, values):
            if previous is not None and previous != self.property('settings_card_layout'):
                self._fit_settings_window()
            self._sync_frame()

    def set_host_layout(self, portrait, work_area=None):
        area = QRect(*work_area) if work_area is not None else (self._host_work_area or self.screen().availableGeometry())
        previous = self._host_work_area
        if previous == area and self.property('settings_portrait') == portrait:
            return
        self.setProperty('settings_portrait', portrait)
        self._host_work_area = area
        self._fit_settings_window(initial=previous is None,
                                  center=previous is None or not previous.intersects(area))

    @classmethod
    def initial_size(cls, mode, portrait):
        width = cls.SINGLE_COLUMN_WIDTH if mode == 'vertical' else cls.DEFAULT_WIDTH
        limit = cls.PORTRAIT_WIDTH if portrait and mode != 'horizontal' else (
            cls.SINGLE_COLUMN_WIDTH if mode == 'vertical' else None)
        return width, cls.DEFAULT_HEIGHT, limit

    def _fit_settings_window(self, *, initial=False, center=False):
        if self.isMaximized():
            return
        area = self._host_work_area or self.screen().availableGeometry()
        bounds = area.adjusted(24, 36, -24, -36)
        mode = self.property('settings_card_layout')
        width, height, limit = self.initial_size(mode, self.property('settings_portrait'))
        if not initial:
            width, height = self.width(), self.height()
        if limit is not None and width > limit:
            if self._layout_restore_width is None:
                self._layout_restore_width = width
            width = limit
        elif limit is None and self._layout_restore_width is not None:
            width, self._layout_restore_width = self._layout_restore_width, None
        self.setMinimumSize(min(760, bounds.width()), min(520, bounds.height()))
        self.resize(min(width, bounds.width()), min(height, bounds.height()))
        if self._host_work_area is None:
            return
        if center:
            self.move(bounds.center() - self.rect().center())
        else:
            self.move(max(bounds.left(), min(self.x(), bounds.right() - self.width() + 1)),
                      max(bounds.top(), min(self.y(), bounds.bottom() - self.height() + 1)))

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_frame()

    def paintEvent(self, event):
        from .settings_material_paint import glass_tint, window_background_tint
        tint = window_background_tint(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        rect = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        if self._native_corners:
            # DWM clips the whole window; another client curve exposes its backing.
            path = QPainterPath()
            path.addRect(QRectF(self.rect()))
        else:
            path = continuous_path(rect, 22)
        painter.setClipPath(path)
        from .settings_material import base_color
        if self._native_glass:
            color = glass_tint(self, tint)
            if color.alpha() == 0:
                # Windows passes mouse input through fully transparent layered pixels.
                color.setAlpha(1)
        else:
            color = theme.qcolor(tint or base_color(self, 'background', theme.BG))
            color.setAlpha(255)
        painter.fillPath(path, color)
        if not self._native_corners:
            painter.setPen(QPen(theme.qcolor(theme.BORDER_STRONG), 1))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(path)
