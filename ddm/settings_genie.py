"""设置窗口与侧栏设置按钮之间的轻量神灯动效。"""
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QWidget

from . import motion


def button_center(host):
    button = getattr(getattr(host, 'sidebar', None), 'settings_button', None)
    if isinstance(button, QWidget) and button.isVisible() and not button.window().isMinimized():
        return button.mapToGlobal(button.rect().center()).toTuple()


def _edge(t, u, origin, target):
    # 远端先展开，靠近按钮的一端稍后离开。收起时沿原曲线返回。
    pin = min(1., max(0., (origin.x() - target.x()) / target.width()))
    delay = .32 * (1 - abs(u - pin) / max(pin, 1 - pin)) ** 2
    q = 1 - (1 - max(0., (t - delay) / (1 - delay))) ** 3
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

    def __init__(self, screen, origin, target, picture):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint
                         | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_QuitOnClose, False)
        self.picture = picture
        bounds = target.united(QRect(origin.x() - 12, origin.y() - 8, 24, 16))
        self.setScreen(screen)
        self.setGeometry(bounds)
        self.origin = origin - bounds.topLeft()
        self.target = target.translated(-bounds.topLeft())
        self.animation = QVariantAnimation(self)
        self.animation.valueChanged.connect(self.update_frame)
        self.animation.finished.connect(self.finish)

    def play(self, start, end):
        if _Sheet.active is not None and _Sheet.active is not self:
            _Sheet.active.finish()
        _Sheet.active = self
        self.animation.stop()
        self.animation.setDuration(max(1, round(abs(end - start) * (220 if end else 240))))
        self.animation.setStartValue(start)
        self.animation.setEndValue(end)
        self.progress = start
        self.show()
        self.animation.start()
        if end:
            # Start on the first visible frame, not an empty transparent layer.
            self.animation.setCurrentTime(12)

    def finish(self):
        self.animation.stop()
        self.hide()
        self.deleteLater()
        _Sheet.active = None

    def update_frame(self, value):
        self.progress = value
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setOpacity(min(1., self.progress * 7))
        if self.progress >= .90:
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            painter.drawPixmap(self.target, self.picture)
            painter.end()
            return
        scale = self.devicePixelRatioF()
        count = min(160, self.picture.width())
        step = self.picture.width() / count
        x, y, h = _edge(self.progress, 0, self.origin, self.target)
        left = round(x * scale)
        for i in range(1, count + 1):
            x, top, height = _edge(self.progress, i / count, self.origin, self.target)
            right = round(x * scale)
            if right > left:
                dest = QRectF(left / scale, (y + top) / 2, (right - left) / scale, (h + height) / 2)
                src = QRectF((i - 1) * step, 0, step, self.picture.height())
                painter.drawPixmap(dest, self.picture, src)
            left, y, h = right, top, height
        painter.end()


class SettingsGenie(QObject):
    @classmethod
    def attach(cls, dialog, center):
        if center and motion.enabled():
            origin = QPoint(*center)
            if dialog.screen().geometry().contains(origin):
                dialog.installEventFilter(cls(dialog, origin))

    def __init__(self, dialog, origin):
        super().__init__(dialog)
        self.origin = origin
        self.opening = None

    def _capture(self):
        dialog = self.parent()
        if not dialog.screen().geometry().contains(self.origin) or dialog.isMinimized():
            return None
        # 原生嵌入页在另一个进程中，QWidget.render 无法捕获它。
        container = getattr(dialog, 'host_container', None)
        if container is not None and dialog.stack.currentWidget() is container:
            return None
        # One logical-resolution render even on high-DPI displays.
        picture = QPixmap(dialog.size())
        picture.fill(Qt.transparent)
        dialog.render(picture)
        return _Sheet(dialog.screen(), self.origin, dialog.geometry(), picture)

    def _open(self):
        if not self.parent().isVisible():
            return
        try:
            self.opening = self._capture()
            if self.opening is not None:
                self.opening.animation.finished.connect(self._restore)
                self.opening.play(0., 1.)
        finally:
            if self.opening is None:
                self._restore()

    def _restore(self):
        self.opening = None
        self.parent().setWindowOpacity(1.)

    def eventFilter(self, dialog, event):
        if event.type() == QEvent.Show and not event.spontaneous():
            if _Sheet.active is not None:
                _Sheet.active.finish()
            dialog.setWindowOpacity(0.)
            QTimer.singleShot(0, self, self._open)
        elif event.type() == QEvent.Hide and not event.spontaneous():
            dialog.removeEventFilter(self)
            self.deleteLater()
            sheet = self.opening
            if sheet is not None:
                sheet.animation.finished.disconnect(self._restore)
                self._restore()
                sheet.play(sheet.progress, 0.)
            elif dialog.windowOpacity() == 0:
                self._restore()
            elif motion.enabled():
                sheet = self._capture()
                if sheet is not None:
                    sheet.play(1., 0.)
        return False
