"""设置窗口与侧栏设置按钮之间的轻量神灯动效。"""
import time

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, Qt, QEasingCurve, QTimeLine, QTimer, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QApplication, QWidget

from . import motion_profile, motion, settings_genie_glass
from .settings_backdrop import apply_blur, handoff_glass, set_window_corners

_ALIGNED = .96
_CLOSE_MS = motion_profile.value('genie', 'close')


def button_center(host):
    button = getattr(getattr(host, 'sidebar', None), 'settings_button', None)
    if isinstance(button, QWidget) and button.isVisible() and not button.window().isMinimized():
        return button.mapToGlobal(button.rect().center()).toTuple()


def _edge(t, u, origin, target, *, lag=True, delay_ratio=motion_profile.value('genie', 'lag') / 100,
          bend_ratio=motion_profile.value('genie', 'bend') / 100):
    # 远端先展开，靠近按钮的一端稍后离开。收起时沿原曲线返回。
    delay = 0.
    if lag:
        pin = min(1., max(0., (origin.x() - target.x()) / target.width()))
        delay = delay_ratio * (1 - abs(u - pin) / max(pin, 1 - pin)) ** 2
    phase = max(0., min(1., (t - delay) / (_ALIGNED - delay)))
    q = phase * phase * (3 - 2 * phase)
    start = origin.x() + (u - .5) * 24
    x = start + (target.x() + target.width() * u - start) * q
    h = target.height()
    height = 16 * (1 - q) + h * q * (1 - bend_ratio * .8 * (1 - q))
    dy = target.y() + h / 2 - origin.y()
    bend = bend_ratio * .52 * h * (1 if dy > 0 else -1)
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
        self.glass = bool(dialog._native_glass)
        self.setScreen(screen)
        # Set the size before winId() creates the hidden native target. Qt
        # defers later geometry changes until show(), after our first commit.
        bounds = target.united(QRect(origin.x() - 12, origin.y() - 8, 24, 16))
        self.setGeometry(bounds)
        self.layer = settings_genie_glass.create(self, picture) if self.glass else None
        self.rectangular = self.glass and self.layer is None
        if self.rectangular:
            bounds = target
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
        if self.rectangular:
            self.destination = target
            self.winId()
            if dialog._native_corners:
                set_window_corners(self, True)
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
        if self.rectangular:
            self._position_glass()
        self.show()
        if start == 1. and QApplication.platformName() == 'windows':
            # The dialog teardown can occupy the next turn of the event loop.
            QTimer.singleShot(0, self, self._start_close)
        else:
            self.animation.start()

    def _start_close(self):
        if _Sheet.active is self:
            self.animation.start()

    def _present_close_frame(self):
        # Prime the backing store before showing the snapshot.
        self.progress = 1.
        if self.layer is not None:
            self._draw_glass()
        # The native composition already contains the controls.
        motion.prime_window(self, self.picture if self.layer is None else None, self.target.topLeft())

    def _position_glass(self):
        # Windows blurs the whole HWND, even outside a mask. Fit the HWND to
        # the moving controls and keep both edges on the same curved path.
        if self.progress >= _ALIGNED:
            self.setGeometry(self.destination)
            return
        left, top, height = _edge(self.progress, 0., self.origin, self.target, lag=False)
        right, _, _ = _edge(self.progress, 1., self.origin, self.target, lag=False)
        frame = QRect(round(left), round(top), round(right - left), round(height))
        self.setGeometry(frame.translated(self.destination.topLeft()))

    def finish(self):
        self.animation.stop()
        self.hide()
        if self.layer is not None:
            self.layer.close()
        self.deleteLater()
        _Sheet.active = None

    def update_frame(self, value):
        previous = self.progress
        self.progress = self.start + (self.end - self.start) * value
        if self.layer is not None:
            try:
                self._draw_glass()
            except OSError:
                # A lost device must not strand the hidden settings dialog.
                self.animation.stop()
                self.animation.finished.emit()
            return
        if self.rectangular:
            self._position_glass()
        if self.progress < _ALIGNED:
            self.update()
        elif previous < _ALIGNED:
            # finished can hide the sheet before a queued update reaches paintEvent.
            self.repaint()

    def _draw_glass(self):
        self.layer.draw(self._strips(), min(1., self.progress * 7))

    def paintEvent(self, event):
        if self.layer is not None:
            return
        painter = QPainter(self)
        painter.setOpacity(min(1., self.progress * 7))
        t = self.progress
        if t >= _ALIGNED:
            painter.drawPixmap(self.target.topLeft(), self.picture)
            painter.end()
            return
        if self.rectangular:
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            painter.drawPixmap(self.rect(), self.picture)
            painter.end()
            return
        scale = self.devicePixelRatioF()
        for left, top, right, bottom, start, end in self._strips():
            dest = QRectF(left / scale, top / scale, (right - left) / scale, (bottom - top) / scale)
            src = QRectF(start, 0, end - start, self.picture.height())
            painter.drawPixmap(dest, self.picture, src)
        painter.end()

    def _strips(self):
        return sheet_strips(self.progress, self.origin, self.target, self.picture, self.devicePixelRatioF())


def sheet_strips(t, origin, target, picture, scale, **shape):
    """Physical pixel boundaries shared by the native sheet and the motion lab."""
    if t >= _ALIGNED:
        left, top = (target.topLeft() * scale).toPoint().toTuple()
        yield left, top, left + picture.width(), top + picture.height(), 0, picture.width()
        return
    count = min(settings_genie_glass.MAX_STRIPS, picture.width())
    step = picture.width() / count
    x, y, h = _edge(t, 0, origin, target, **shape)
    left = round(x * scale)
    for i in range(1, count + 1):
        x, top, height = _edge(t, i / count, origin, target, **shape)
        right = round(x * scale)
        if right > left:
            upper = round((y + top) * scale / 2)
            lower = round((y + top + h + height) * scale / 2)
            yield left, upper, right, lower, round((i - 1) * step), round(i * step)
        left, y, h = right, top, height


class SettingsGenie(QObject):
    motionStarted = Signal(int)
    restored = Signal()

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
        if center and dialog.updatesEnabled() and dialog.property('settings_panel_motion') and motion.enabled():
            origin = QPoint(*center)
            if dialog.screen().geometry().contains(origin):
                genie = cls(dialog, origin, started)
                dialog.installEventFilter(genie)
                return genie

    def __init__(self, dialog, origin, started):
        super().__init__(dialog)
        self.origin = origin
        self.started = started
        dialog.aboutToFinish.connect(self._close)
        self.opening = None
        self.closing = None
        self._input_filter_installed = False

    def _watch_opening_input(self):
        if not self._input_filter_installed:
            app = QApplication.instance()
            if app is not None:
                app.installEventFilter(self)
                self._input_filter_installed = True

    def _unwatch_opening_input(self):
        if self._input_filter_installed:
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)
            self._input_filter_installed = False

    def _capture(self):
        dialog = self.parent()
        if not dialog.screen().geometry().contains(self.origin) or dialog.isMinimized():
            return None
        # 原生嵌入页在另一个进程中，QWidget.render 无法捕获它。
        container = getattr(dialog, 'host_container', None)
        if container is not None and dialog.stack.currentWidget() is container:
            return None
        # Keep the native pixel grid through the last frame.
        sheet = _Sheet(dialog, self.origin, dialog.grab())
        if sheet.rectangular and not apply_blur(sheet, True):
            # Keep live glass instead of switching material during handoff.
            sheet.deleteLater()
            return None
        return sheet

    def _open(self):
        if not self._input_filter_installed or not self.parent().isVisible():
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
                duration = max(148, min(220, 332 - elapsed))
                duration = max(1, round(duration * motion_profile.value('genie') / 220))
                self.opening.play(0., 1., duration=duration)
                self.motionStarted.emit(duration)
        finally:
            if self.opening is None:
                self._restore()

    def _restore(self):
        dialog = self.parent()
        self._unwatch_opening_input()
        dialog.setUpdatesEnabled(True)
        if dialog.isVisible():
            dialog.repaint()
        dialog.setWindowOpacity(1.)
        if self.opening is not None:
            self.opening.finish()
            self.opening = None
        if dialog.isVisible():
            self.restored.emit()

    def _close(self):
        # Capture while the controls are available. Start motion only on Hide.
        dialog = self.parent()
        if dialog.isVisible() and dialog.windowOpacity() and dialog.property('settings_panel_motion') and motion.enabled():
            self.closing = self._capture()
            if self.closing is not None and QApplication.platformName() == 'windows':
                try:
                    self.closing._present_close_frame()
                    if self.closing.glass:
                        handoff_glass(dialog, self.closing)
                    else:
                        # Cover the native hide before Windows exposes the wall.
                        self.closing.show()
                        self.closing.repaint()
                except OSError:
                    self.closing.finish()
                    self.closing = None

    def eventFilter(self, dialog, event):
        kind = event.type()
        if (kind in (QEvent.Wheel, QEvent.MouseButtonPress, QEvent.MouseButtonDblClick)
                and self._input_filter_installed and isinstance(dialog, QWidget)
                and (dialog is self.parent() or self.parent().isAncestorOf(dialog))):
            self._restore()
        if kind not in (QEvent.Show, QEvent.Hide) or dialog is not self.parent():
            return False
        if kind == QEvent.Show and not event.spontaneous():
            if _Sheet.active is not None:
                _Sheet.active.finish()
            # grab() renders the controls itself. Avoid another full native paint
            # in front of the first motion frame while the dialog is invisible.
            dialog.setUpdatesEnabled(False)
            dialog.setWindowOpacity(0.)
            # A first click can arrive before the queued snapshot is captured.
            self._watch_opening_input()
            QTimer.singleShot(0, self, self._open)
        elif kind == QEvent.Hide and not event.spontaneous():
            self._unwatch_opening_input()
            dialog.aboutToFinish.disconnect(self._close)
            dialog.removeEventFilter(self)
            self.deleteLater()
            sheet = self.opening
            if sheet is not None:
                sheet.animation.finished.disconnect(self._restore)
                self.opening = None
                self._restore()
                sheet.play(sheet.progress, 0.)
            elif self.closing is not None:
                self.closing.play(1., 0.)
                self.closing = None
            elif dialog.windowOpacity() == 0:
                self._restore()
        return False
