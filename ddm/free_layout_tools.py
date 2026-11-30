"""Collapsible wall drawing tools hosted beside the account row during editing."""
from PySide6.QtCore import QEvent, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QApplication, QButtonGroup, QFrame, QGridLayout,
                               QHBoxLayout, QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from . import motion, theme


class DrawingRatios(QWidget):
    ratioChanged = Signal(object)
    ratios = {'自由': None, '16:9': 16/9, '9:16': 9/16, '4:3': 4/3, '1:1': 1.0}

    def __init__(self):
        super().__init__()
        self.setAccessibleName('手绘比例')
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(4)
        self.buttons = {}
        group = QButtonGroup(self)
        for index, label in enumerate(self.ratios):
            button = QToolButton(objectName='LayoutCard')
            button.setText(label)
            button.setAccessibleName('自由绘制' if label == '自由' else f'按 {label} 绘制')
            button.setToolTip(button.accessibleName())
            button.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            button.setIconSize(QSize(25, 20))
            button.setCursor(Qt.PointingHandCursor)
            button.setCheckable(True)
            button.setChecked(index == 0)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            grid.addWidget(button, index // 3, index % 3)
            grid.setColumnStretch(index % 3, 1)
            group.addButton(button)
            self.buttons[label] = button
        group.buttonClicked.connect(lambda button: self.ratioChanged.emit(self.ratios[button.text()]))
        theme.signals().changed.connect(self.refresh_icons)
        self.refresh_icons()

    def refresh_icons(self):
        for label, button in self.buttons.items():
            ratio = self.ratios[label]
            icon = QIcon()
            for state, color in ((QIcon.Off, theme.TEXT2), (QIcon.On, theme.ACCENT)):
                image = QPixmap(50, 40)
                image.setDevicePixelRatio(2)
                image.fill(Qt.transparent)
                with QPainter(image) as p:
                    p.setRenderHint(QPainter.Antialiasing)
                    p.setPen(QPen(theme.qcolor(color), 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                    if ratio is None:
                        path = QPainterPath()
                        for x, dx in ((2, 1), (23, -1)):
                            for y, dy in ((3, 1), (17, -1)):
                                path.moveTo(x + 4*dx, y)
                                path.lineTo(x, y)
                                path.lineTo(x, y + 4*dy)
                        p.drawPath(path)
                    else:
                        h = min(18, 23 / ratio)
                        w = h * ratio
                        p.drawRoundedRect(QRectF((25-w)/2, (20-h)/2, w, h), 2, 2)
                icon.addPixmap(image, QIcon.Normal, state)
            button.setIcon(icon)


class DrawerHandle(QAbstractButton):
    def __init__(self, drawer):
        super().__init__(drawer)
        self.drawer = drawer
        self.setAccessibleName('展开或收起绘制工具')
        self.setCheckable(True)
        self.setChecked(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(18)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAttribute(Qt.WA_Hover)
        self.press_y = None
        self.dragging = False

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        active = self.underMouse() or self.hasFocus() or self.isDown()
        p.setPen(Qt.NoPen)
        if active:
            p.setBrush(theme.qcolor(theme.ACCENT_SOFT if self.isDown() else theme.CONTENT_HOVER))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 0, -1, 0), 8, 8)
        width = min(max(12, self.width()-12), 42 if active else 32)
        p.setBrush(theme.qcolor(theme.ACCENT if active else theme.TEXT2))
        p.drawRoundedRect(QRectF((self.width()-width)/2, (self.height()-4)/2, width, 4), 2, 2)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.press_y = event.globalPosition().y()
            self.start_height = self.drawer.body.height() if self.drawer.body.isVisible() else 0
            self.dragging = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.press_y is not None and not self.drawer.sidebar.collapsed:
            delta = self.press_y - event.globalPosition().y()
            if self.dragging or abs(delta) >= QApplication.startDragDistance():
                self.dragging = True
                self.drawer.slide.stop()
                self.drawer.body.show()
                self.drawer.body.setFixedHeight(round(max(0, min(self.drawer.open_height(), self.start_height+delta))))
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.dragging and event.button() == Qt.LeftButton:
            self.setDown(False)
            self.setChecked(event.globalPosition().y() < self.press_y)
            self.drawer.target_height = -1
            self.drawer.toggle_tools(self.isChecked())
            self.dragging = False
            self.press_y = None
            return
        self.press_y = None
        super().mouseReleaseEvent(event)


class DrawingDrawer(QFrame):
    def __init__(self, editor, panel):
        super().__init__(editor)
        self.editor = editor
        self.sidebar = editor.host.sidebar
        self.restore_collapsed = False
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        self.body = QFrame()
        self.body.setFixedHeight(0)
        body = QVBoxLayout(self.body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(4)
        box.addWidget(self.body)
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setWidget(panel)
        body.addWidget(self.scroll)
        self.actions = QFrame()
        action_box = QVBoxLayout(self.actions)
        action_box.setContentsMargins(0, 0, 0, 0)
        action_box.setSpacing(3)
        self.commands = QHBoxLayout()
        self.footer = QHBoxLayout()
        action_box.addLayout(self.commands)
        action_box.addLayout(self.footer)
        body.addWidget(self.actions)
        self.toggle = DrawerHandle(self)
        self.toggle.clicked.connect(self.toggle_tools)
        box.insertWidget(0, self.toggle)
        self.slide = QVariantAnimation(self)
        self.slide.setDuration(motion.SWITCH_TRANSITION_MS)
        self.slide.setEasingCurve(motion.THEME_WAVE_EASING)
        self.slide.valueChanged.connect(self.body.setFixedHeight)
        self.slide.finished.connect(lambda: self.body.setVisible(self.target_height > 0))
        self.target_height = -1
        self.hide()

    def attach(self):
        sb = self.sidebar
        if self in sb._column_order:
            return
        self.restore_collapsed = sb.collapsed
        if sb.collapsed:
            sb.set_collapsed(False, animate=False)
        # Portrait borrows the account row for its top toolbar and restores
        # landscape children in _column_order. Keep the same drawer throughout.
        sb._column_order.insert(sb._column_order.index(sb.account_row), self)
        index = (sb._layout.indexOf(sb.account_row) if sb.side == 'left'
                 else sb._layout.indexOf(sb.scroll) + 1)
        sb._layout.insertWidget(index, self)
        sb.collapsedChanged.connect(self.sidebar_collapsed)
        self.sync(animate=True)
        sb.installEventFilter(self)
        self.show()

    def detach(self):
        sb = self.sidebar
        if self not in sb._column_order:
            return
        sb.removeEventFilter(self)
        self.slide.stop()
        self.target_height = -1
        sb.collapsedChanged.disconnect(self.sidebar_collapsed)
        sb._column_order.remove(self)
        sb._layout.removeWidget(self)
        self.hide()
        self.setParent(self.editor)
        if self.restore_collapsed:
            sb.set_collapsed(True, animate=False)

    def sidebar_collapsed(self, collapsed):
        self.restore_collapsed = False
        self.sync(animate=True)

    def toggle_tools(self, checked):
        if self.sidebar.collapsed:
            self.toggle.setChecked(True)
            self.sidebar.set_collapsed(False, animate=False)
        self.sync(animate=True)

    def open_height(self):
        height = self.sidebar.window().height()
        limit = min(200, height // 5) if self.sidebar.side == 'top' else min(480, height * 2 // 5)
        self.scroll.setFixedHeight(max(80, limit))
        return self.scroll.height() + self.actions.sizeHint().height() + self.body.layout().spacing()

    def sync(self, animate=False):
        sb = self.sidebar
        expanded = self.toggle.isChecked() and not sb.collapsed
        label = '收起绘制工具' if expanded else '展开绘制工具'
        self.toggle.setToolTip(label)
        self.toggle.setAccessibleName(label)
        target = self.open_height() if expanded else 0
        if target == self.target_height:
            return
        current = self.body.height() if not self.body.isHidden() else 0
        self.target_height = target
        self.slide.stop()
        if animate and current != target and motion.enabled():
            self.body.show()
            self.slide.setStartValue(current)
            self.slide.setEndValue(target)
            self.slide.start()
        else:
            self.body.setFixedHeight(target)
            self.body.setVisible(expanded)

    def eventFilter(self, watched, event):
        if watched is self.sidebar and event.type() == QEvent.Resize:
            self.sync()
        return super().eventFilter(watched, event)
