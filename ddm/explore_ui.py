"""Non-activating guide surfaces, positioned in global Qt coordinates."""
import re

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, QTimer, Signal, QVariantAnimation
from PySide6.QtGui import QPainter, QPainterPath, QPen, QRegion
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from . import motion, motion_profile, theme
from .playback_material import _popup_settings, paint_playback_popup
from .settings_backdrop import apply_blur
from .settings_navigation import _icon
from .ui import ActionButton


def _action(text, signal):
    button = ActionButton(text)
    button.setAutoDefault(False)
    button.setFocusPolicy(Qt.NoFocus)
    button.clicked.connect(signal.emit)
    return button


def _label():
    label = QLabel()
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(True)
    label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return label


class _Mark(QLabel):
    def __init__(self):
        super().__init__()
        self.setContentsMargins(22, 0, 0, 0)
        self.setMinimumHeight(18)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.icon = 'guide'

    def paintEvent(self, event):
        with QPainter(self) as painter:
            color = theme.qcolor(theme.TEXT2 if self.icon == 'eye' else theme.ACCENT)
            _icon(painter, self.icon, QRectF(0, (self.height() - 17) / 2, 17, 17), color)
            painter.setPen(theme.qcolor(theme.TEXT1) if self.icon == 'guide' else color)
            painter.drawText(self.contentsRect(), Qt.AlignVCenter | Qt.AlignLeft, self.text())


class _Tool(QWidget):
    def __init__(self, parent, *, transparent=False):
        flags = (Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus
                 | Qt.NoDropShadowWindowHint | Qt.WindowStaysOnTopHint)
        if transparent:
            flags |= Qt.WindowTransparentForInput
        super().__init__(parent.window(), flags)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, transparent)
        self.setProperty('customControlSurface', True)
        theme.signals().changed.connect(self.update)


class _Surface(_Tool):
    radius = 16

    def __init__(self, parent):
        super().__init__(parent)
        self.setProperty('playbackGlassPopup', True)
        self._blur = False
        self._flash = QTimer(self, singleShot=True)
        self._flash.timeout.connect(self.update)

    def showEvent(self, event):
        super().showEvent(event)
        self._blur = apply_blur(self, (_popup_settings(self) or {}).get('settings_glass_enabled') is True)
        self._clip_blur()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._blur:
            self._clip_blur()

    def _clip_blur(self):
        # The native backdrop otherwise fills the transparent corners of the HWND.
        if self._blur:
            path = QPainterPath()
            path.addRoundedRect(QRectF(self.rect()), self.radius, self.radius)
            self.setMask(QRegion(path.toFillPolygon().toPolygon()))
        else:
            self.clearMask()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            rect = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
            paint_playback_popup(self, painter, rect, self.radius)
            if self._flash.isActive():
                painter.setRenderHint(QPainter.Antialiasing)
                painter.setPen(QPen(theme.qcolor(theme.ACCENT), 2))
                painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), self.radius, self.radius)


class ExploreBar(_Surface):
    exitRequested = Signal()
    settingsRequested = Signal()
    radius = 24

    def __init__(self, parent):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 6, 7, 6)
        row.setSpacing(8)
        mark = _Mark()
        mark.setText('自由探索')
        mark.setStyleSheet('font-weight: 600;')
        row.addWidget(mark)
        self.hint = QLabel('悬停查看说明，按 Esc 退出', objectName='SettingsHint')
        self.hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row.addWidget(self.hint, 1)
        self.settings_button = _action('浏览设置', self.settingsRequested)
        self.exit_button = _action('退出', self.exitRequested)
        self.exit_button.setObjectName('PrimaryButton')
        self.exit_button.setAccessibleName('退出自由探索')
        row.addWidget(self.settings_button)
        row.addWidget(self.exit_button)
        self._delay = QTimer(self, singleShot=True)
        self._delay.timeout.connect(self._shrink)
        self._motion = QVariantAnimation(self)
        self._motion.setDuration(motion_profile.value('bar'))
        self._motion.setEasingCurve(motion_profile.curve('bar', motion.THEME_WAVE_EASING))
        self._motion.setStartValue(1.)
        self._motion.setEndValue(0.)
        self._motion.valueChanged.connect(self.place)

    def showEvent(self, event):
        super().showEvent(event)
        self._motion.stop()
        self._motion.setCurrentTime(0)
        self.place()
        self._delay.start(3000)

    def _shrink(self):
        if motion.enabled():
            self._motion.start()
        else:
            self._motion.setCurrentTime(self._motion.duration())

    def place(self):
        owner = self.parentWidget()
        minimum = self.layout().minimumSize()
        extra = self.hint.sizeHint().width()
        width = minimum.width() + (round(extra * self._motion.currentValue())
                                   if owner.width() >= minimum.width() + extra + 16 else 0)
        point = owner.mapToGlobal(QPoint((owner.width() - width) // 2, 12))
        self.setGeometry(point.x(), point.y(), width, minimum.height())


class _Bindings(QLabel):
    """Keep the readable shortcut string while drawing each key separately."""

    def __init__(self):
        super().__init__(objectName='SettingsHint')
        self.setTextFormat(Qt.PlainText)
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.keys = []

    def set_keys(self, bindings):
        self.keys = [re.split(r'\+(?=.)', text) for text in bindings]
        self.setText('快捷键　' + '  /  '.join(bindings) if bindings else '')
        self.setVisible(bool(bindings))

    def heightForWidth(self, width):
        return self._layout_keys(width)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.translate(0, max(0, (self.height() - self.heightForWidth(self.width())) // 2))
            self._layout_keys(self.width(), painter)

    def _layout_keys(self, width, painter=None):
        metrics = self.fontMetrics()
        line = metrics.height() + 6
        start = metrics.horizontalAdvance('快捷键') + 8
        if painter:
            painter.setPen(theme.qcolor(theme.TEXT2))
            painter.drawText(QRect(0, 0, start, line), Qt.AlignVCenter, '快捷键')
        y = 0
        for group in self.keys:
            x, row = start, line
            for key in group:
                w = min(max(line, width - start), max(line, metrics.horizontalAdvance(key) + 12))
                if x > start and x + w > width:
                    x, y, row = start, y + row + 4, line
                flags = Qt.AlignCenter | Qt.TextWrapAnywhere
                h = max(line, metrics.boundingRect(QRect(0, 0, w - 10, 4096), flags, key).height() + 6)
                if painter:
                    painter.setPen(QPen(theme.qcolor(theme.BORDER_STRONG), 1))
                    painter.setBrush(theme.qcolor(theme.CONTENT_HOVER))
                    painter.drawRoundedRect(QRectF(x + .5, y + .5, w - 1, h - 1), 5, 5)
                    painter.setPen(theme.qcolor(theme.TEXT1))
                    painter.drawText(QRect(x + 5, y + 3, w - 10, h - 6), flags, key)
                x += w + 4
                row = max(row, h)
            y += row + 4
        return max(0, y - 4)


def _tip_box(owner, rect, width, height, screen, avoid):
    if screen.isEmpty():
        return QRect()
    width, height = min(width, screen.width()), min(height, screen.height())
    host = QRect(owner.mapToGlobal(QPoint()), owner.size()).intersected(screen)
    x, y = rect.center().x() - width // 2, rect.center().y() - height // 2
    right = (rect.right() + 1, y)
    vertical = [(x, rect.bottom() + 1), (x, rect.top() - height)]
    sidebar = getattr(owner, 'sidebar', None)
    on_left = (sidebar is not None and sidebar.isVisible() and getattr(sidebar, 'side', 'left') == 'left'
               and sidebar.rect().contains(sidebar.mapFromGlobal(rect.center())))
    positions = ([right, *vertical] if on_left else [*vertical, right]) + [(rect.left() - width, y)]
    candidates = []
    local = (owner.isVisible() and not owner.isMinimized() and host.contains(rect.center())
             and host.width() >= width and host.height() >= height)
    for bounds in ([host, screen] if local else [screen]):
        for left, top in positions:
            box = QRect(max(bounds.left(), min(left, bounds.right() - width + 1)),
                        max(bounds.top(), min(top, bounds.bottom() - height + 1)), width, height)
            if not box.intersects(rect) and not box.intersects(avoid):
                return box
            candidates.append(box)
            if box.intersects(avoid):
                for x2, y2 in ((box.x(), avoid.bottom() + 1), (avoid.right() + 1, box.y()),
                               (avoid.left() - width, box.y()), (box.x(), avoid.top() - height)):
                    shifted = QRect(x2, y2, width, height)
                    if bounds.contains(shifted):
                        if not shifted.intersects(rect) and shifted.intersects(rect.adjusted(-32, -32, 32, 32)):
                            return shifted
                        candidates.append(shifted)

    # A full video or wall may itself fill the screen. Keep the exit bar clear.
    def overlap(box):
        covered = box.intersected(rect)
        gap = (max(0, rect.left() - box.right(), box.left() - rect.right()) +
               max(0, rect.top() - box.bottom(), box.top() - rect.bottom()))
        return box.intersects(avoid), covered.width() * covered.height(), gap
    return min(candidates, key=overlap)


class ExploreBubble(_Surface):
    detailRequested = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 13, 16, 13)
        layout.setSpacing(9)
        heading = QHBoxLayout()
        self.title = _label()
        self.title.setStyleSheet(f'font-size: {theme.FONT_BODY}px; font-weight: 600;')
        self.mode = _Mark()
        heading.addWidget(self.title, 1)
        heading.addWidget(self.mode)
        layout.addLayout(heading)
        self.description = _label()
        layout.addWidget(self.description)
        footer = QHBoxLayout()
        self.bindings = _Bindings()
        self.detail_button = _action('查看详情', self.detailRequested)
        footer.addWidget(self.bindings, 1)
        footer.addWidget(self.detail_button, 0, Qt.AlignRight)
        layout.addLayout(footer)

    def show_tip(self, rect, title, description, bindings, can_navigate, has_detail, avoid=None):
        screen = QApplication.screenAt(rect.center()) or self.parentWidget().screen()
        if rect.isEmpty() or not screen.availableGeometry().intersects(rect):
            self.hide()
            return
        self.title.setText(title)
        self.description.setText(description)
        self.mode.icon = 'external_link' if can_navigate else 'eye'
        self.mode.setText('可浏览' if can_navigate else '只读')
        self.bindings.set_keys(bindings)
        self.detail_button.setVisible(has_detail)
        # Drop the previous tip's minimum height before positioning the new one.
        self.layout().activate()
        area = screen.availableGeometry().adjusted(6, 6, -6, -6)
        width = min(326, area.width())
        height = min(self.layout().totalHeightForWidth(width), area.height())
        self.setGeometry(_tip_box(self.parentWidget(), rect, width, height, area, avoid or QRect()))
        self.show()
        self.raise_()

    def emphasize(self):
        self._flash.start(420)
        self.update()


class ExploreOutline(_Tool):
    def __init__(self, parent):
        super().__init__(parent, transparent=True)

    def frame(self, rect):
        if rect.isEmpty():
            self.hide()
            return
        self.setGeometry(rect.adjusted(-2, -2, 2, 2))
        self.show()
        self.raise_()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(theme.qcolor(theme.ACCENT), 2))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 9, 9)
