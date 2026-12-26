"""轻量界面动效；尊重 Windows 的系统动画开关。"""
import ctypes
import math
import sys

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QPoint, QPointF, QRectF, QPropertyAnimation, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QContextMenuEvent, QPainter, QPainterPath, QPixmap, QPolygonF, QRegion, QTransform
from PySide6.QtWidgets import QApplication, QDialog, QGraphicsOpacityEffect, QMenu, QStackedWidget, QTabBar, QTabWidget
from . import motion_profile
from .corner_geometry import continuous_path

THEME_WAVE_MS = motion_profile.value('theme')
THEME_WAVE_EASING = QEasingCurve(QEasingCurve.BezierSpline)
THEME_WAVE_EASING.addCubicBezierSegment(QPointF(.23, 1), QPointF(.32, 1), QPointF(1, 1))
CONTROL_FEEDBACK_MS = 160
SWITCH_TRANSITION_MS = motion_profile.value('switch')
# BewlyCat Radio.vue: thumb transform uses the emphasized easing token.
SWITCH_TRANSITION_EASING = QEasingCurve(QEasingCurve.BezierSpline)
SWITCH_TRANSITION_EASING.addCubicBezierSegment(QPointF(.34, 1.3), QPointF(.64, 1), QPointF(1, 1))


def enabled() -> bool:
    if sys.platform == "win32":
        allowed = ctypes.c_int(1)
        # SPI_GETCLIENTAREAANIMATION
        if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(allowed), 0):
            return bool(allowed.value)
    return True


def prime_window(window, picture=None, offset=QPointF()):
    """Submit the layered HWND before dialog teardown can delay its first Qt paint."""
    window.winId()
    store = window.backingStore()
    region = QRegion(window.rect())
    store.resize(window.size())
    store.beginPaint(region)
    with QPainter(store.paintDevice()) as painter:
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.fillRect(window.rect(), Qt.transparent)
        if picture is not None:
            painter.drawPixmap(offset, picture)
    store.endPaint()
    store.flush(region, window.windowHandle())


def spring_step(value, velocity, target, elapsed, *, response=.5, damping_ratio=.84):
    """Advance one interruptible spring in small steps, including after a delayed UI frame."""
    elapsed = min(.08, elapsed)
    steps = max(1, math.ceil(elapsed * 120))
    dt = elapsed / steps
    omega = 2 * math.pi / response
    stiffness, damping = omega * omega, 2 * damping_ratio * omega
    for _ in range(steps):
        velocity += (-damping * velocity - stiffness * (value - target)) * dt
        value += velocity * dt
    return value, velocity


class AnimatedDialog(QDialog):
    """窗口保持不透明，只通过位置变化呈现入场。"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self._entrance = QVariantAnimation(self)
        self._entrance.setDuration(motion_profile.value('dialog'))
        self._entrance.setEasingCurve(motion_profile.curve('dialog', QEasingCurve.OutCubic))
        self._entrance.setStartValue(0.0)
        self._entrance.setEndValue(1.0)
        self._entrance.valueChanged.connect(self._reveal)
        self._moving = False

    def _reveal(self, progress):
        self._moving = True
        self.move(self._entrance_target + QPoint(0, round(motion_profile.value('dialog', 'distance') * (1 - progress))))
        self._moving = False

    def showEvent(self, event):
        super().showEvent(event)
        if enabled():
            self._entrance_target = self.pos()
            self._entrance.setCurrentTime(0)
            self._reveal(0.0)
            self._entrance.start()

    def moveEvent(self, event):
        if not self._moving and self._entrance.state() == QAbstractAnimation.Running:
            self._entrance.stop()
        super().moveEvent(event)

    def hideEvent(self, event):
        interrupted = self._entrance.state() == QAbstractAnimation.Running
        self._entrance.stop()
        if interrupted:
            self.move(self._entrance_target)
        super().hideEvent(event)


class AnimatedMenu(QMenu):
    """鼠标右键菜单轻微滑入；点击或键盘操作立即停止位移。"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self._animate_entry = False
        self._entrance = QVariantAnimation(self)
        self._entrance.setDuration(motion_profile.value('menu'))
        self._entrance.setEasingCurve(motion_profile.curve('menu', QEasingCurve.OutCubic))
        self._entrance.setStartValue(0.0)
        self._entrance.setEndValue(1.0)
        self._entrance.valueChanged.connect(self._reveal)

    def exec_context(self, event):
        self._animate_entry = event.reason() == QContextMenuEvent.Mouse
        # Qt 自带菜单淡入会将窗口设为透明，与位置动画叠加产生闪变。
        effects = (Qt.UI_FadeMenu, Qt.UI_AnimateMenu)
        previous = [QApplication.isEffectEnabled(effect) for effect in effects]
        for effect in effects:
            QApplication.setEffectEnabled(effect, False)
        try:
            return self.exec(event.globalPos())
        finally:
            for effect, allowed in zip(effects, previous):
                QApplication.setEffectEnabled(effect, allowed)

    def _reveal(self, progress):
        self.move(self._target + QPoint(0, round(self._offset * (1 - progress))))

    def showEvent(self, event):
        super().showEvent(event)
        if not self._animate_entry or not enabled():
            return
        self._target = self.pos()
        bounds = self.screen().availableGeometry()
        self._offset = min(motion_profile.value('menu', 'distance'), max(0, bounds.bottom() - self.geometry().bottom()))
        if not self._offset:
            self._offset = -min(motion_profile.value('menu', 'distance'), max(0, self.y() - bounds.top()))
        self._entrance.setCurrentTime(0)
        self._reveal(0.0)
        self._entrance.start()

    def mousePressEvent(self, event):
        self._entrance.stop()
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        self._entrance.stop()
        super().keyPressEvent(event)

    def hideEvent(self, event):
        self._entrance.stop()
        self._animate_entry = False
        super().hideEvent(event)


def lifted_drag(pixmap, hotspot):
    """拖影放大并留出阴影空间，保持鼠标在卡片上的相对位置。"""
    if not enabled():
        return pixmap, hotspot
    scale, padding = 1.055, 10
    ratio = pixmap.devicePixelRatio()
    lifted = pixmap.scaled(round(pixmap.width() * scale), round(pixmap.height() * scale),
                           Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    margin = round(padding * ratio)
    result = QPixmap(lifted.width() + 2 * margin, lifted.height() + 2 * margin)
    result.setDevicePixelRatio(ratio)
    result.fill(Qt.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(0, 0, 0, 18))
    width, height = lifted.width() / ratio, lifted.height() / ratio
    for spread in (8, 6, 4, 2):
        painter.drawPath(continuous_path(QRectF(padding - spread, padding + 3 - spread,
                                              round(width + 2 * spread), round(height + 2 * spread)), 12))
    painter.drawPixmap(QPoint(padding, padding), lifted)
    painter.end()
    return result, QPoint(round(hotspot.x() * scale) + padding,
                          round(hotspot.y() * scale) + padding)


class _SegmentTabBar(QTabBar):
    def __init__(self, parent):
        super().__init__(parent)
        from .ui.selection import SegmentMotion
        self._selection = SegmentMotion(self, self._tab_rects, self.currentIndex, self._choose_segment)
        self._selection.watch(self)
        self.currentChanged.connect(self._selection.sync)
        self.setAttribute(Qt.WA_StyledBackground)

    def _tab_rects(self):
        return {index: QRectF(self.tabRect(index)).adjusted(2, 2, -2, -2)
                for index in range(self.count()) if self.isTabVisible(index)
                and (self.isTabEnabled(index) or index == self.currentIndex())}

    def _choose_segment(self, index):
        self.tabBarClicked.emit(index)
        self.setCurrentIndex(index)

    def tabLayoutChange(self):
        super().tabLayoutChange()
        if hasattr(self, '_selection'):
            self._selection.sync()

    def showEvent(self, event):
        super().showEvent(event)
        self._selection.sync()

    def paintEvent(self, event):
        from PySide6.QtWidgets import QStyle, QStyleOption, QStyleOptionTab, QStylePainter
        panel = QStyleOption()
        panel.initFrom(self)
        painter = QStylePainter(self)
        painter.drawPrimitive(QStyle.PE_Widget, panel)
        self._selection.paint(painter)
        for index in range(self.count()):
            if not self.isTabVisible(index):
                continue
            option = QStyleOptionTab()
            self.initStyleOption(option, index)
            if self._selection.dragging():
                option.state &= ~QStyle.State_MouseOver
            if option.state & QStyle.State_MouseOver and not option.state & QStyle.State_Selected:
                # Qt's tab hover fill can ignore the QSS radius. Clip it to the selection pill.
                rect = QRectF(option.rect).adjusted(2, 2, -2, -2)
                path = QPainterPath()
                path.addRoundedRect(rect, rect.height() / 2, rect.height() / 2)
                painter.save()
                painter.setRenderHint(QPainter.Antialiasing)
                painter.setClipPath(path, Qt.IntersectClip)
                painter.drawControl(QStyle.CE_TabBarTab, option)
                painter.restore()
                continue
            painter.drawControl(QStyle.CE_TabBarTab, option)
        painter.end()


class SlidingTabs(QTabWidget):
    """鼠标切换插件页时轻微滑入，不改变页面透明度。"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setTabBar(_SegmentTabBar(self))
        self._slide = QPropertyAnimation(self)
        self._slide.setPropertyName(b"pos")
        self._slide.setDuration(motion_profile.value('tabs'))
        self._slide.setEasingCurve(motion_profile.curve('tabs', QEasingCurve.OutCubic))
        self.currentChanged.connect(self._reveal_page)

    def finish_transition(self):
        target = self._slide.targetObject()
        self._slide.stop()
        if target is not None:
            target.move(self._slide.endValue())

    def _reveal_page(self, index):
        self.finish_transition()
        pointer = QApplication.mouseButtons() or self.tabBar()._selection.committing()
        if index < 0 or not self.isVisible() or not pointer or not enabled():
            return
        page = self.widget(index)
        target = page.pos()
        self._slide.setTargetObject(page)
        self._slide.setStartValue(target + QPoint(motion_profile.value('tabs', 'distance'), 0))
        self._slide.setEndValue(target)
        self._slide.start()

    def hideEvent(self, event):
        self.finish_transition()
        super().hideEvent(event)


class PageRevealEffect(QGraphicsOpacityEffect):
    """切页时只合成一张快照，避免每帧重新绘制整页控件。"""
    def __init__(self, page, direction):
        super().__init__(page)
        self.direction = direction
        self.distance = motion_profile.value('page', 'distance')
        self._snapshot = None
        self._offset = QPoint()

    def _content_rect(self):
        from PySide6.QtWidgets import QScrollArea
        from .ui.basics import TitleLabel
        page = self.parent()
        body = page.rect()
        title = page.findChild(TitleLabel)
        if title is not None and title.isVisible():
            body.setTop(max(0, title.mapTo(page, QPoint(0, title.height())).y()))
        scroll = page if isinstance(page, QScrollArea) else getattr(page, 'scroll', None)
        if isinstance(scroll, QScrollArea) and scroll.verticalScrollBar().isVisible():
            body.setRight(scroll.verticalScrollBar().mapTo(page, QPoint()).x() - 1)
        return body

    def draw(self, painter):
        if self._snapshot is None:
            self._snapshot = self.sourcePixmap(Qt.LogicalCoordinates, self._offset)
            self._body = self._content_rect()
            self._fixed = QRegion(self.parent().rect()) - QRegion(self._body)
        # Keep the heading and scrollbar still. Clip both source and destination
        # so a copy of the heading cannot slide into the first card.
        painter.save()
        painter.setClipRegion(self._fixed, Qt.IntersectClip)
        painter.drawPixmap(self._offset, self._snapshot)
        painter.restore()
        paint_page_body(painter, self._snapshot, self._body, self._offset, self.opacity(),
                        self.direction * self.distance)


def paint_page_body(painter, snapshot, body, offset, opacity, distance):
    painter.save()
    painter.setOpacity(opacity)
    shift = distance * (1 - opacity) / .25
    scale = snapshot.devicePixelRatio()
    painter.setClipRect(body, Qt.IntersectClip)
    painter.translate(0, round(shift * scale) / scale)
    painter.setClipRect(body, Qt.IntersectClip)
    painter.drawPixmap(offset, snapshot)
    painter.restore()


class SettingsStack(QStackedWidget):
    """鼠标切换设置页时滑入并淡入，连续切换从当前透明度接续。"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self._fade = QVariantAnimation(self)
        self._fade.setDuration(motion_profile.value('page'))
        self._page_index = 0
        self._fade.setEasingCurve(motion_profile.curve('page', QEasingCurve.OutCubic))
        self._fade.valueChanged.connect(self._set_opacity)
        self._fade.finished.connect(self.finish_transition)
        # Release the snapshot even if the animation clock stops advancing.
        self._reveal_deadline = QTimer(self)
        self._reveal_deadline.setSingleShot(True)
        self._reveal_deadline.timeout.connect(self.finish_transition)
        self._effect = None
        self.currentChanged.connect(self.finish_transition)

    def hasHeightForWidth(self):
        if self.property('embeddedSettings'):
            # The worker container owns the size; hidden pages must not enlarge its HWND.
            return False
        return super().hasHeightForWidth()

    def _set_opacity(self, value):
        if self._effect is not None:
            self._effect.setOpacity(value)

    def finish_transition(self):
        self._reveal_deadline.stop()
        self._fade.stop()
        if self._effect is not None:
            page = self._effect.parent()
            self._effect = None
            page.setGraphicsEffect(None)

    def select_direction(self, index):
        # A host request selects a category before its native page is ready.
        direction = 1 if index > self._page_index else -1
        self._page_index = index
        return direction

    def show_page(self, index: int, animate=False):
        direction = self.select_direction(index)
        if index == self.currentIndex():
            return
        start = self._effect.opacity() if self._effect is not None else .75
        self.finish_transition()
        self.setCurrentIndex(index)
        if animate:
            self.reveal_page(direction, start)

    def reveal_page(self, direction, start=.75):
        self.finish_transition()
        page = self.currentWidget()
        if not direction or not self.isVisible() or not enabled() or page.graphicsEffect() is not None:
            return
        from .settings_layout import settle_page_columns
        settle_page_columns(page)
        # Apply only to the actual page. Never composite the foreign HWND or its siblings.
        self._effect = PageRevealEffect(page, direction)
        self._effect.setOpacity(start)
        page.setGraphicsEffect(self._effect)
        self._fade.setStartValue(start)
        self._fade.setEndValue(1.0)
        self._reveal_deadline.start(self._fade.duration() + 100)
        self._fade.start()

    def hideEvent(self, event):
        self.finish_transition()
        super().hideEvent(event)

    def resizeEvent(self, event):
        self.finish_transition()
        super().resizeEvent(event)


PAPER_DISMISS_MS = motion_profile.value('paper')


def paper_animation(owner, frame, finished):
    animation = QVariantAnimation(owner)
    animation.setDuration(PAPER_DISMISS_MS)
    animation.setEasingCurve(motion_profile.curve('paper', THEME_WAVE_EASING))
    animation.setStartValue(0.0)
    animation.setEndValue(1.0)
    animation.valueChanged.connect(frame)
    animation.finished.connect(finished)
    return animation


def paint_paper_discard(painter, rect, paper, progress):
    """Notification paper-slot exit, shared with dismissible SC cards."""
    painter.save()
    painter.translate(rect.topLeft())
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    painter.setOpacity(min(1.0, (1.0 - progress) * 3))
    width, height = rect.width(), rect.height()
    for index in range(12):
        top, bottom = height * index / 12, height * (index + 1) / 12
        points = []
        for x, y in ((0, top), (width, top), (width, bottom), (0, bottom)):
            bend = progress * (0.5 + 0.5 * y / height)
            points.append(QPointF(x + (width - 12 - x) * bend,
                                 y + (height - 4 - y) * progress))
        source = QPolygonF([QPointF(0, top), QPointF(width, top),
                            QPointF(width, bottom), QPointF(0, bottom)])
        transform = QTransform()
        if QTransform.quadToQuad(source, QPolygonF(points), transform):
            painter.save()
            painter.setTransform(transform, True)
            scale = paper.devicePixelRatio()
            painter.drawPixmap(QRectF(0, top, width, bottom - top), paper,
                               QRectF(0, top * scale, width * scale, (bottom - top) * scale))
            painter.restore()
    painter.restore()
