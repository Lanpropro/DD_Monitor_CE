"""设置窗口与侧栏设置按钮之间的轻量神灯动效。"""
from PySide6.QtCore import QEvent, QObject, QPoint, QPropertyAnimation, QRect, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QWidget

from . import motion, theme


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


def start_opening(host, request):
    """Animate the shell while the worker builds this request's controls."""
    from .settings_window import SettingsWindow
    center = button_center(host)
    if not center or not motion.enabled() or not host.screen().geometry().contains(QPoint(*center)):
        return None
    mode = request['settings']['settings_card_layout']
    width, height, limit = SettingsWindow.initial_size(mode, request['portrait'])
    area = QRect(*request['work_area']).adjusted(24, 36, -24, -36)
    target = QRect(0, 0, min(limit or width, area.width()), min(height, area.height()))
    target.moveCenter(area.center())

    request['settings_origin'] = center
    sheet = _Sheet(host.screen(), QPoint(*center), target, None)
    sheet.two_columns = mode == 'horizontal' or (mode != 'vertical' and not request['portrait'])
    sheet.winId()
    sheet.windowHandle().setTransientParent(host.windowHandle())
    sheet.play(0., 1., hold=True)
    return sheet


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
        self.animation.finished.connect(self._ended)

    def _ended(self):
        if not self.hold:
            self.finish()

    def play(self, start, end, *, hold=False):
        if _Sheet.active is not None and _Sheet.active is not self:
            _Sheet.active.finish()
        _Sheet.active = self
        self.hold = hold
        self.animation.stop()
        self.animation.setDuration(max(1, round(abs(end - start) * (280 if end else 240))))
        self.animation.setStartValue(start)
        self.animation.setEndValue(end)
        self.progress = start
        self.show()
        self.animation.start()

    def finish(self):
        self.animation.stop()
        self.hide()
        self.deleteLater()
        _Sheet.active = None

    def update_frame(self, value):
        self.progress = value
        self.update()

    def _paint_shell(self, painter):
        # Warp only the panel outlines. No previous settings or bitmap
        # scaling are needed while the worker builds the controls.
        from .settings_material import BASE_COLORS
        colors = BASE_COLORS[theme.is_light()]
        width, height = self.target.width(), self.target.height()
        painter.setRenderHint(QPainter.Antialiasing)

        def panel(left, top, w, h, radius, color):
            def point(x, y):
                px, py, span = _edge(self.progress, x / width, self.origin, self.target)
                return px, py + span * y / height

            path = QPainterPath()
            right, bottom = left + w, top + h
            path.moveTo(*point(left, top + radius))
            for y, start, end, dx, dy in ((top, left, right, radius, radius),
                                          (bottom, right, left, -radius, -radius)):
                path.quadTo(*point(start, y), *point(start + dx, y))
                steps = max(1, w // 24)
                for i in range(1, steps + 1):
                    path.lineTo(*point(start + dx + (end - start - 2 * dx) * i / steps, y))
                path.quadTo(*point(end, y), *point(end, y + dy))
                path.lineTo(*point(end, top + bottom - y - dy))
            painter.fillPath(path, color)

        panel(0, 0, width, height, 22, QColor(colors['background']))
        panel(20, 152, 194, 38, 9, theme.qcolor(theme.ACCENT_SOFT))
        card = QColor(colors['card'])
        content = width - 280
        if content >= 760 and width > height and self.two_columns:
            content = (content - 16) // 2
            panel(268 + content, 118, content, 136, 14, card)
        panel(252, 118, content, 236, 14, card)
        if height >= 570:
            panel(252, 380, content, 172, 14, card)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setOpacity(min(1., self.progress * 7))
        if self.picture is None:
            self._paint_shell(painter)
            painter.end()
            return
        if self.progress >= .96:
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
    def attach(cls, dialog, center, *, revealed=None):
        if center and motion.enabled():
            origin = QPoint(*center)
            if dialog.screen().geometry().contains(origin):
                dialog.installEventFilter(cls(dialog, origin, revealed))
                return
        if revealed is not None:
            revealed()

    def __init__(self, dialog, origin, revealed):
        super().__init__(dialog)
        self.fade = None
        if revealed is not None:
            self.fade = QPropertyAnimation(dialog, b'windowOpacity', self)
            self.fade.setDuration(64)
            self.fade.setStartValue(0.)
            self.fade.setEndValue(1.)
            self.fade.finished.connect(revealed)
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
            if self.fade is None:
                QTimer.singleShot(0, self, self._open)
            else:
                self.fade.start()
        elif event.type() == QEvent.Hide and not event.spontaneous():
            dialog.removeEventFilter(self)
            self.deleteLater()
            if self.fade is not None and self.fade.state() == QPropertyAnimation.Running:
                self.fade.stop()
                self._restore()
                return False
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
