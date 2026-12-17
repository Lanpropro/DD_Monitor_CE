"""设置窗口与侧栏设置按钮之间的轻量神灯动效。"""
import time

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, Qt, QEasingCurve, QTimeLine, QTimer
from PySide6.QtGui import QPainter, QRegion
from PySide6.QtWidgets import QApplication, QWidget

from . import motion
from .settings_material_paint import glass_tint, window_background_tint

_ALIGNED = .96
_REVEAL_MS = 54
_CLOSE_MS = 208


def button_center(host):
    button = getattr(getattr(host, 'sidebar', None), 'settings_button', None)
    if isinstance(button, QWidget) and button.isVisible() and not button.window().isMinimized():
        return button.mapToGlobal(button.rect().center()).toTuple()


def _edge(t, u, origin, target):
    # 远端先展开，靠近按钮的一端稍后离开。收起时沿原曲线返回。
    pin = min(1., max(0., (origin.x() - target.x()) / target.width()))
    delay = .20 * (1 - abs(u - pin) / max(pin, 1 - pin)) ** 2
    phase = max(0., min(1., (t - delay) / (_ALIGNED - delay)))
    q = phase * phase * (3 - 2 * phase)
    start = origin.x() + (u - .5) * 24
    x = start + (target.x() + target.width() * u - start) * q
    h = target.height()
    height = 16 * (1 - q) + h * q * (1 - .32 * .8 * (1 - q))
    dy = target.y() + h / 2 - origin.y()
    bend = .32 * .52 * h * (1 if dy > 0 else -1)
    center = origin.y() + dy * q + bend * q * (1 - q)
    return x, center - height / 2, height


class _Sheet(QWidget):
    # 收起时对话框已交还给原关闭流程，快照仅保留到动画结束。
    active = None

    def __init__(self, dialog, origin, picture):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint
                         | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_QuitOnClose, False)
        self.picture = picture
        screen, target = dialog.screen(), dialog.geometry()
        bounds = target.united(QRect(origin.x() - 12, origin.y() - 8, 24, 16))
        self.setScreen(screen)
        self.setGeometry(bounds)
        self.origin = origin - bounds.topLeft()
        # Windows rounds both window positions separately at fractional DPI.
        # Rounding the relative offset instead can shift the text by one pixel.
        base = screen.geometry().topLeft()
        scale = picture.devicePixelRatioF()
        offset = (target.topLeft() - base) * scale - (bounds.topLeft() - base) * scale
        self.target = QRectF(QPointF(offset) / scale, picture.deviceIndependentSize())
        # Keep the host's foreign QWindow alive after the dialog is destroyed.
        # Otherwise Windows raises the host over the entire closing animation.
        self.owner_window = dialog.windowHandle().transientParent()
        if self.owner_window is not None:
            self.winId()
            self.windowHandle().setTransientParent(self.owner_window)
        self.glass = dialog._native_glass
        if self.glass:
            # A Windows backdrop blurs the entire layered HWND, even outside
            # its mask. Composite the current controls over their own tint.
            tint = glass_tint(dialog, window_background_tint(dialog))
            tint.setAlpha(255)
            painter = QPainter(self.picture)
            painter.setCompositionMode(QPainter.CompositionMode_DestinationOver)
            if dialog._native_corners:
                painter.fillRect(dialog.rect(), tint)
            else:
                from .corner_geometry import continuous_path
                painter.setRenderHint(QPainter.Antialiasing)
                rect = QRectF(dialog.rect()).adjusted(.5, .5, -.5, -.5)
                painter.fillPath(continuous_path(rect, 22), tint)
            painter.end()
        self.fade = None
        self.animation = QTimeLine(_CLOSE_MS, self)
        self.animation.setEasingCurve(QEasingCurve.Linear)
        # QTimeLine has its own timer, independent of the global 16 ms animation tick.
        self.animation.setUpdateInterval(max(6, round(1000 / max(60, screen.refreshRate()))))
        self.animation.valueChanged.connect(self.update_frame)

    def play(self, start, end, *, duration=_CLOSE_MS):
        if _Sheet.active is not None and _Sheet.active is not self:
            _Sheet.active.finish()
        _Sheet.active = self
        self.animation.stop()
        self.animation.setDuration(max(1, round(abs(end - start) * duration)))
        self.start, self.end = start, end
        self.progress = start
        if end == 0.:
            self.animation.finished.connect(self.finish)
        self.show()
        if start == 1. and QApplication.platformName() == 'windows':
            self._present_close_frame()
            # The dialog teardown can occupy the next turn of the event loop.
            QTimer.singleShot(0, self, self._start_close)
        else:
            self.animation.start()

    def _start_close(self):
        if _Sheet.active is self:
            self.animation.start()

    def _present_close_frame(self):
        # A new HWND has not been exposed yet, so repaint() alone won't submit
        # the initial frame before QDialog.done hides the original window.
        store = self.backingStore()
        region = QRegion(self.rect())
        store.resize(self.size())
        store.beginPaint(region)
        painter = QPainter(store.paintDevice())
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.fillRect(self.rect(), Qt.transparent)
        painter.drawPixmap(self.target.topLeft(), self.picture)
        painter.end()
        store.endPaint()
        store.flush(region, self.windowHandle())

    def reveal(self):
        # Only the aligned snapshot fades. The live controls stay fully opaque.
        if not self.glass:
            self.finish()
            return
        self.fade = QTimeLine(_REVEAL_MS, self)
        self.fade.setUpdateInterval(self.animation.updateInterval())
        self.fade.setDirection(QTimeLine.Backward)
        self.fade.valueChanged.connect(self.setWindowOpacity)
        self.fade.finished.connect(self.finish)
        self.fade.start()

    def finish(self):
        self.animation.stop()
        if self.fade is not None:
            self.fade.stop()
        self.hide()
        self.deleteLater()
        _Sheet.active = None

    def update_frame(self, value):
        previous = self.progress
        self.progress = self.start + (self.end - self.start) * value
        if self.progress < _ALIGNED:
            self.update()
        elif previous < _ALIGNED:
            # finished can hide the sheet before a queued update reaches paintEvent.
            self.repaint()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setOpacity(min(1., self.progress * 7))
        t = self.progress
        if t >= _ALIGNED:
            painter.drawPixmap(self.target.topLeft(), self.picture)
            painter.end()
            return
        scale = self.devicePixelRatioF()
        count = min(128, self.picture.width())
        step = self.picture.width() / count
        x, y, h = _edge(t, 0, self.origin, self.target)
        left = round(x * scale)
        for i in range(1, count + 1):
            x, top, height = _edge(t, i / count, self.origin, self.target)
            right = round(x * scale)
            if right > left:
                dest = QRectF(left / scale, (y + top) / 2, (right - left) / scale, (h + height) / 2)
                start = round((i - 1) * step)
                src = QRectF(start, 0, round(i * step) - start, self.picture.height())
                painter.drawPixmap(dest, self.picture, src)
            left, y, h = right, top, height
        painter.end()


class SettingsGenie(QObject):
    @staticmethod
    def after_close(callback):
        sheet = _Sheet.active
        if sheet is not None and sheet.end == 0.:
            # A reopen cancels the old timeline and its pending preparation.
            sheet.animation.finished.connect(callback)
        else:
            callback()

    @classmethod
    def attach(cls, dialog, center, *, started=None):
        if center and dialog.updatesEnabled() and motion.enabled():
            origin = QPoint(*center)
            if dialog.screen().geometry().contains(origin):
                dialog.installEventFilter(cls(dialog, origin, started))

    def __init__(self, dialog, origin, started):
        super().__init__(dialog)
        self.origin = origin
        self.started = started
        dialog.aboutToFinish.connect(self._close)
        self.opening = None

    def _capture(self):
        dialog = self.parent()
        if not dialog.screen().geometry().contains(self.origin) or dialog.isMinimized():
            return None
        # 原生嵌入页在另一个进程中，QWidget.render 无法捕获它。
        container = getattr(dialog, 'host_container', None)
        if container is not None and dialog.stack.currentWidget() is container:
            return None
        # Keep the native pixel grid through the last frame.
        return _Sheet(dialog, self.origin, dialog.grab())

    def _open(self):
        if not self.parent().isVisible():
            return
        try:
            # A disabled widget's grab omits its children.
            self.parent().setUpdatesEnabled(True)
            self.opening = self._capture()
            if self.opening is not None:
                self.parent().setUpdatesEnabled(False)
                self.opening.animation.finished.connect(self._restore)
                # Reserve the final native paint while the aligned sheet stays visible.
                elapsed = 0 if self.started is None else round((time.perf_counter() - self.started) * 1000)
                budget = 332 - elapsed
                if self.opening.glass:
                    duration = max(132, min(208, budget - _REVEAL_MS))
                else:
                    duration = max(148, min(220, budget))
                self.opening.play(0., 1., duration=duration)
        finally:
            if self.opening is None:
                self._restore()

    def _restore(self):
        dialog = self.parent()
        dialog.setUpdatesEnabled(True)
        if dialog.isVisible():
            dialog.repaint()
        dialog.setWindowOpacity(1.)
        if self.opening is not None:
            self.opening.reveal()
            self.opening = None

    def _close(self):
        # Hide arrives after Windows has already removed the original HWND.
        dialog = self.parent()
        if dialog.isVisible() and dialog.windowOpacity() and motion.enabled():
            sheet = self._capture()
            if sheet is not None:
                sheet.play(1., 0.)

    def eventFilter(self, dialog, event):
        if event.type() == QEvent.Show and not event.spontaneous():
            if _Sheet.active is not None:
                _Sheet.active.finish()
            # grab() renders the controls itself. Avoid another full native paint
            # in front of the first motion frame while the dialog is invisible.
            dialog.setUpdatesEnabled(False)
            dialog.setWindowOpacity(0.)
            QTimer.singleShot(0, self, self._open)
        elif event.type() == QEvent.Hide and not event.spontaneous():
            dialog.aboutToFinish.disconnect(self._close)
            dialog.removeEventFilter(self)
            self.deleteLater()
            sheet = self.opening
            if sheet is not None:
                sheet.animation.finished.disconnect(self._restore)
                self.opening = None
                self._restore()
                sheet.play(sheet.progress, 0.)
            elif dialog.windowOpacity() == 0:
                self._restore()
        return False
