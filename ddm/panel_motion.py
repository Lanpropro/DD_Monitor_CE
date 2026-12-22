"""Short, reversible transitions for the sidebar's floating panels."""
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QEvent, QObject, QPoint, QPointF, QRect, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QApplication, QGraphicsOpacityEffect, QWidget
from shiboken6 import isValid

from . import motion_profile, motion


# Opening ms, closing ms, initial width and height relative to the panel.
_PROFILES = {
    kind: (motion_profile.value(kind), motion_profile.value(kind, 'close'),
           motion_profile.value(kind, 'width') / 100, motion_profile.value(kind, 'height') / 100)
    for kind in motion_profile.PANELS
}


def _enabled(anchor):
    settings = getattr(anchor.window(), 'settings', {})
    return settings.get('settings_panel_motion') is not False and motion.enabled()


def show_panel(panel, anchor, kind):
    """Keep popup grabs, focus, hit targets and dismissal on the real widget."""
    if not panel.isVisible():
        animate_panel(panel, anchor, kind)


def animate_panel(panel, anchor, kind):
    """Also works from a toolbar dialog's Show event, before the native window appears."""
    previous = _Surface.active
    progress = 0.
    if previous is not None:
        if not previous.opening and previous.kind == kind and previous.anchor is anchor:
            progress = previous.progress
        previous.finish()
    if (anchor is None or not isValid(anchor) or not anchor.isVisible() or not _enabled(anchor)
            or anchor.window().isMinimized() or not panel.updatesEnabled()
            or (not panel.isWindow() and panel.graphicsEffect() is not None)):
        if not panel.isVisible():
            panel.show()
        return
    if not hasattr(panel, '_panel_motion'):
        panel._panel_motion = _PanelMotion(panel)
    panel._panel_motion.show(anchor, kind, progress)


class _PanelMotion(QObject, QAbstractNativeEventFilter):
    def __init__(self, panel):
        QObject.__init__(self, panel)
        QAbstractNativeEventFilter.__init__(self)
        self.hwnd = None
        panel.destroyed.connect(self._stop_native)

    def show(self, anchor, kind, progress):
        panel = self.parent()
        self.anchor = anchor
        self.kind = kind
        if panel.isWindow():
            # Keep Windows hit testing active even on the first click.
            panel.setWindowOpacity(1 / 255)
        if not panel.isVisible():
            panel.show()
        if not panel.isVisible() or panel.screen() != anchor.screen():
            self.restore()
            return
        # showEvent populates the notification rows and determines the final size.
        picture = panel.grab()
        if not panel.isWindow():
            effect = QGraphicsOpacityEffect(panel)
            effect.setOpacity(0.)
            panel.setGraphicsEffect(effect)
        panel.installEventFilter(self)
        if panel.isWindow() and QApplication.platformName() == 'windows':
            self.hwnd = int(panel.winId())
            QApplication.instance().installNativeEventFilter(self)
        _Surface(self, picture).play(True, progress)

    def _stop_native(self):
        if self.hwnd is not None:
            self.hwnd = None
            QApplication.instance().removeNativeEventFilter(self)

    def nativeEventFilter(self, event_type, message):
        # Qt sends Hide after ShowWindow(SW_HIDE). Submit the first frame while
        # the old HWND is still on screen, including for hide() without Close.
        msg = wintypes.MSG.from_address(int(message))
        if (msg.message == 0x0018 and msg.hWnd == self.hwnd and not msg.wParam
                and not msg.lParam and _Surface.active is None and self._can_close()):
            _Surface(self, self.parent().grab()).play(False, 1.)
        return False, 0

    def _can_close(self):
        return (isValid(self.anchor) and self.anchor.isVisible() and not self.anchor.window().isMinimized()
                and self.parent().screen() == self.anchor.screen() and _enabled(self.anchor))

    def restore(self):
        panel = self.parent()
        if panel.isWindow():
            panel.setWindowOpacity(1.)
        else:
            panel.setGraphicsEffect(None)

    def eventFilter(self, panel, event):
        if event.type() != QEvent.Hide:
            return False
        panel.removeEventFilter(self)
        native = self.hwnd is not None
        self._stop_native()
        surface = _Surface.active
        reversing = surface is not None and surface.opening and surface.controller is self
        if reversing:
            self.restore()
        if event.spontaneous() or not self._can_close():
            if reversing:
                surface.finish()
        elif reversing:
            surface.play(False, surface.progress)
        elif surface is None and not native:
            # A late Windows snapshot would show the panel again after a blank frame.
            _Surface(self, panel.grab()).play(False, 1.)
        return False


class _Surface(QWidget):
    """A single noninteractive snapshot. Closing may outlive the source dialog."""
    active = None

    def __init__(self, controller, picture):
        panel = controller.parent()
        owner = controller.anchor.window()
        # An embedded editor must not gain a second top-level activation target.
        flags = Qt.Widget
        if panel.isWindow():
            flags = (Qt.Tool | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint
                     | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
        super().__init__(owner, flags)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_QuitOnClose, False)
        self.anchor = controller.anchor
        self.controller = controller
        self.picture = picture
        self.kind = controller.kind
        origin = panel.mapToGlobal(QPoint())
        if self.isWindow():
            self.setScreen(panel.screen())
        self.setGeometry(QRect(origin if self.isWindow() else owner.mapFromGlobal(origin), panel.size()))
        point = self.anchor.mapToGlobal(self.anchor.rect().center()) - origin
        self.pivot = QPointF(max(0, min(point.x(), self.width())), max(0, min(point.y(), self.height())))
        self.animation = QVariantAnimation(self)
        self.animation.valueChanged.connect(self._step)
        self.animation.finished.connect(self.finish)
        # A stalled animation clock must not leave the real panel transparent.
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(self.finish)

    def play(self, opening, progress):
        self.animation.stop()
        self.opening = opening
        if not opening and progress <= 0:
            self.finish()
            return
        up, down, _, _ = _PROFILES[self.kind]
        self.animation.setDuration(max(1, round(up * (1 - progress) if opening else down * progress)))
        self.animation.setStartValue(progress)
        self.animation.setEndValue(1. if opening else 0.)
        self.progress = progress
        if _Surface.active is not self:
            _Surface.active = self
            if not opening and self.isWindow() and QApplication.platformName() == 'windows':
                motion.prime_window(self, self.picture)
            self.show()
            QApplication.instance().installEventFilter(self)
        self.deadline.start(self.animation.duration() + 100)
        self.animation.start()

    def _step(self, progress):
        self.progress = progress
        self.update()

    def finish(self):
        if _Surface.active is not self:
            return
        _Surface.active = None
        QApplication.instance().removeEventFilter(self)
        self.deadline.stop()
        self.animation.stop()
        if self.opening and isValid(self.controller):
            self.controller.restore()
        self.hide()
        self.deleteLater()

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in (QEvent.Hide, QEvent.Close, QEvent.Destroy):
            if watched is self.parent():
                self.finish()
        elif self.opening and kind in (QEvent.Move, QEvent.Resize):
            if isValid(self.controller) and watched is self.controller.parent():
                self.finish()
        elif (self.opening and kind in (QEvent.MouseButtonPress, QEvent.Wheel, QEvent.InputMethod, QEvent.KeyPress)
              and (kind != QEvent.KeyPress or event.key() != Qt.Key_Escape)
              and isinstance(watched, QWidget) and isValid(self.controller)):
            panel = self.controller.parent()
            if watched is panel or panel.isAncestorOf(watched):
                self.finish()
        return False

    def paintEvent(self, event):
        _, _, sx, sy = _PROFILES[self.kind]
        with QPainter(self) as painter:
            paint_panel(painter, self.picture, self.kind, self.progress, self.pivot, QRectF(self.rect()), sx, sy)


def paint_panel(painter, picture, kind, progress, pivot, bounds, sx, sy):
    remaining = (1. - progress) ** 3
    size = bounds.size()
    size.setWidth(size.width() * (1 - (1 - sx) * remaining))
    size.setHeight(size.height() * (1 - (1 - sy) * remaining))
    direction = pivot - bounds.center()
    origin = QPointF(pivot.x() * (1 - sx), pivot.y() * (1 - sy))
    if kind in ('functions', 'add'):
        origin += direction * (8 / max(1, abs(direction.x()), abs(direction.y())))
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    painter.setOpacity(1. - remaining)
    painter.drawPixmap(QRectF(origin * remaining, size), picture, QRectF(picture.rect()))
