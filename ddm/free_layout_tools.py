"""Collapsible wall drawing tools hosted beside the account row during editing."""
import re

from PySide6.QtCore import QAbstractAnimation, QEvent, QRectF, QSignalBlocker, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QIcon, QPainter, QPainterPath, QPen, QPixmap, QWheelEvent
from PySide6.QtWidgets import (QAbstractButton, QApplication, QBoxLayout, QButtonGroup, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QLayout, QLineEdit, QScrollArea, QSizePolicy, QSpinBox, QToolButton,
                               QVBoxLayout, QWidget)

from . import motion_profile, motion, theme
from .free_layout import GRID_PRESETS, MAX_GRID_DIVISIONS, SIZE
from .ui import SelectControl


class PaneGeometryFields(QWidget):
    submitted = Signal()

    def __init__(self):
        super().__init__()
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(5)
        self.fields = []
        for i, title in enumerate(('左', '上', '宽', '高')):
            label = QLabel(title)
            field = QLineEdit()
            field.setAccessibleName(title + '（画布百分比）')
            field.setToolTip('输入百分比，支持一位小数。按 Enter 应用。')
            field.setMinimumWidth(52)
            field.setMaximumWidth(96)
            field.setAlignment(Qt.AlignCenter)
            field.returnPressed.connect(self.submitted)
            label.setBuddy(field)
            self.fields.append(field)
            row, column = divmod(i, 2)
            grid.addWidget(label, row, column * 2)
            grid.addWidget(field, row, column * 2 + 1)
            grid.setColumnStretch(column * 2 + 1, 1)

    def set_box(self, box):
        left, top, right, bottom = box
        for field, units in zip(self.fields, (left, top, right-left, bottom-top)):
            text = f'{units * 100 / SIZE:g}%'
            if field.text() != text:
                field.setText(text)

    def box(self):
        values = []
        for field in self.fields:
            text = field.text().strip().removesuffix('%').strip()
            if not re.fullmatch(r'[0-9]{1,3}(?:\.[0-9])?', text):
                raise ValueError('请输入百分比，最多一位小数。')
            values.append(round(float(text) * SIZE / 100))
        left, top, width, height = values
        return left, top, left + width, top + height


def _scroll_grid_controls(widget, event):
    parent = widget.parentWidget()
    while parent is not None and not isinstance(parent, QScrollArea):
        parent = parent.parentWidget()
    if parent is None:
        event.ignore()
        return
    viewport = parent.viewport()
    position = event.globalPosition()
    wheel = QWheelEvent(viewport.mapFromGlobal(position), position, event.pixelDelta(), event.angleDelta(),
                        event.buttons(), event.modifiers(), event.phase(), event.inverted(),
                        event.source(), event.pointingDevice())
    QApplication.sendEvent(viewport, wheel)
    event.accept()


class _GridPresetSelect(SelectControl):
    def sizeHint(self):
        return super().sizeHint() + QSize(8, 0)

    def wheelEvent(self, event):
        _scroll_grid_controls(self, event)


class _GridCountSpin(QSpinBox):
    def __init__(self):
        super().__init__()
        self.lineEdit().installEventFilter(self)

    def wheelEvent(self, event):
        _scroll_grid_controls(self, event)

    def eventFilter(self, watched, event):
        if watched is self.lineEdit() and event.type() == QEvent.Wheel:
            self.wheelEvent(event)
            return event.isAccepted()
        return super().eventFilter(watched, event)


class GridOptions(QWidget):
    specChanged = Signal(object)

    def __init__(self):
        super().__init__()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(5)
        title = QLabel('网格规格')
        self.presets = _GridPresetSelect()
        self.presets.setAccessibleName(title.text())
        title.setBuddy(self.presets)
        row = QHBoxLayout()
        row.addWidget(title)
        row.addWidget(self.presets)
        box.addLayout(row)
        for columns, rows in GRID_PRESETS:
            self.presets.addItem(f'{columns} × {rows}', (columns, rows))
        self.presets.addItem('自定义', None)
        self.custom = QWidget()
        counts = QHBoxLayout(self.custom)
        counts.setContentsMargins(0, 0, 0, 0)
        counts.setSpacing(5)
        self.columns, self.rows = _GridCountSpin(), _GridCountSpin()
        for spin, unit in ((self.columns, '列'), (self.rows, '行')):
            spin.setRange(1, MAX_GRID_DIVISIONS)
            spin.setAlignment(Qt.AlignCenter)
            spin.setAccessibleName(f'网格{unit}数')
            spin.setKeyboardTracking(False)
            spin.setMaximumWidth(76)
            spin.setStyleSheet('QSpinBox QLineEdit { background: transparent; border: none; padding: 0; }')
            spin.valueChanged.connect(self._changed)
            counts.addWidget(spin, 1)
            label = QLabel(unit)
            label.setBuddy(spin)
            counts.addWidget(label)
        box.addWidget(self.custom)
        self.presets.currentIndexChanged.connect(self._changed)

    def set_spec(self, spec):
        index = GRID_PRESETS.index(spec) if spec in GRID_PRESETS else len(GRID_PRESETS)
        with QSignalBlocker(self.presets):
            self.presets.setCurrentIndex(index)
        self.sync_counts(spec)
        self.custom.setVisible(spec not in GRID_PRESETS)

    def _changed(self):
        spec = self.presets.currentData()
        self.custom.setVisible(spec is None)
        if spec is not None:
            self.sync_counts(spec)
        self.specChanged.emit(spec or (self.columns.value(), self.rows.value()))

    def sync_counts(self, spec):
        with QSignalBlocker(self.columns), QSignalBlocker(self.rows):
            self.columns.setValue(spec[0])
            self.rows.setValue(spec[1])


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
            button.setAccessibleName('自由绘制' if label == '自由' else f'按 {label} 绘制或调整选中格子')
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

    def set_portrait(self, portrait):
        grid = self.layout()
        columns = len(self.buttons) if portrait else 3
        icon_size = QSize(18, 14) if portrait else QSize(25, 20)
        padding = 'QToolButton#LayoutCard { padding: 1px 2px; }' if portrait else ''
        for index, button in enumerate(self.buttons.values()):
            grid.removeWidget(button)
            grid.addWidget(button, index // columns, index % columns)
            grid.setColumnStretch(index, int(index < columns))
            button.setIconSize(icon_size)
            button.setStyleSheet(padding)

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
        self.press_at = None
        self.dragging = False
        self.single_click = QTimer(self, singleShot=True, timerType=Qt.PreciseTimer)
        self.single_click.timeout.connect(self.click)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        active = self.underMouse() or self.hasFocus() or self.isDown()
        p.setPen(Qt.NoPen)
        if active:
            p.setBrush(theme.qcolor(theme.ACCENT_SOFT if self.isDown() else theme.CONTENT_HOVER))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 0, -1, 0), 8, 8)
        length = min(max(12, (self.height() if self.drawer.portrait else self.width()) - 12),
                     42 if active else 32)
        width, height = (4, length) if self.drawer.portrait else (length, 4)
        p.setBrush(theme.qcolor(theme.ACCENT if active else theme.TEXT2))
        p.drawRoundedRect(QRectF((self.width()-width)/2, (self.height()-height)/2, width, height), 2, 2)

    def pointer(self, event):
        point = event.globalPosition()
        return point.x() if self.drawer.portrait else point.y()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.press_at = self.pointer(event)
            self.start_extent = self.drawer.extent() if self.drawer.body.isVisible() else 0
            self.drag_limit = self.drawer.full_extent()
            self.dragging = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.press_at is not None and not self.drawer.sidebar.collapsed:
            delta = self.press_at - self.pointer(event)
            if self.dragging or abs(delta) >= QApplication.startDragDistance():
                self.dragging = True
                self.single_click.stop()
                self.drawer.slide.stop()
                size = self.drag_extent(event)
                self.drawer.set_extent(size)
                self.drawer.body.setVisible(size > 0)
                event.accept()
                return
        super().mouseMoveEvent(event)

    def drag_extent(self, event):
        return round(max(0, min(self.drag_limit, self.start_extent + self.press_at - self.pointer(event))))

    def mouseDoubleClickEvent(self, event):
        if event.button() != Qt.LeftButton:
            return super().mouseDoubleClickEvent(event)
        self.single_click.stop()
        self.press_at = None
        self.dragging = False
        self.setDown(False)
        self.drawer.toggle_full_extent()
        event.accept()

    def mouseReleaseEvent(self, event):
        if self.dragging and event.button() == Qt.LeftButton:
            size = self.drag_extent(event)
            self.setDown(False)
            self.dragging = False
            self.press_at = None
            self.drawer.finish_drag(size)
            event.accept()
            return
        if event.button() == Qt.LeftButton and self.isDown() and self.hitButton(event.position().toPoint()):
            # Keep the handle under the pointer during the double-click interval.
            self.setDown(False)
            self.press_at = None
            if self.single_click.isActive():
                # Two rapid clicks can hit the handle outside Qt's double-click distance.
                self.single_click.stop()
                self.drawer.toggle_full_extent()
            else:
                self.single_click.start(QApplication.doubleClickInterval())
            event.accept()
            return
        self.press_at = None
        super().mouseReleaseEvent(event)


class DrawingToolScroll(QScrollArea):
    def wheelEvent(self, event):
        if self.verticalScrollBarPolicy() != Qt.ScrollBarAlwaysOff:
            super().wheelEvent(event)
            return
        pixels, angles = event.pixelDelta(), event.angleDelta()
        delta = pixels.x() or pixels.y() or angles.x() or angles.y()
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() - delta)
        event.accept()


class DrawingDrawer(QFrame):
    def __init__(self, editor, panel):
        super().__init__(editor)
        self.editor = editor
        self.sidebar = editor.host.sidebar
        self.portrait_sidebar = self.sidebar.presentation_control.orientation.portrait
        self.restore_collapsed = False
        self.fully_open = False
        self.manual_extent = None
        self.portrait = False
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        box = QBoxLayout(QBoxLayout.TopToBottom, self)
        self.box = box
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        self.body = QFrame()
        self.body.setFixedHeight(0)
        body = QVBoxLayout(self.body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(4)
        box.addWidget(self.body)
        self.scroll = DrawingToolScroll()
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setWidget(panel)
        panel.installEventFilter(self)
        self.scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        body.addWidget(self.scroll, 1)
        self.actions = QFrame()
        action_box = QVBoxLayout(self.actions)
        action_box.setVerticalSizeConstraint(QLayout.SetMinimumSize)
        action_box.setContentsMargins(0, 0, 0, 0)
        action_box.setSpacing(3)
        self.commands_row = QWidget()
        self.commands = QHBoxLayout(self.commands_row)
        self.commands.setContentsMargins(0, 0, 0, 0)
        self.footer = QHBoxLayout()
        action_box.addWidget(self.commands_row)
        action_box.addLayout(self.footer)
        body.addWidget(self.actions)
        self.toggle = DrawerHandle(self)
        self.toggle.clicked.connect(self.toggle_tools)
        box.insertWidget(0, self.toggle)
        self.slide = QVariantAnimation(self)
        self.slide.setDuration(motion_profile.value('tools'))
        self.slide.setEasingCurve(motion_profile.curve('tools', motion.THEME_WAVE_EASING))
        self.slide.valueChanged.connect(self.set_extent)
        self.slide.finished.connect(lambda: self.body.setVisible(self.target_extent > 0))
        self.target_extent = -1
        self.hide()

    def attach(self):
        sb = self.sidebar
        if self in sb._column_order:
            return False
        self.restore_hidden = sb._column.isHidden()
        self.restore_collapsed = sb.collapsed
        sb.set_follow_hidden(False)
        if sb.collapsed:
            sb.set_collapsed(False, animate=False)
        # Portrait borrows the account row for its top toolbar and restores
        # landscape children in _column_order. Keep the same drawer throughout.
        sb._column_order.insert(sb._column_order.index(sb.account_row), self)
        if sb.side == 'left':
            sb._layout.insertWidget(sb._layout.indexOf(sb.account_row), self)
        self.portrait_sidebar.set_drawing_drawer(self)
        sb.collapsedChanged.connect(self.sidebar_collapsed)
        sb.sideChanged.connect(self.sync_orientation)
        self.sync_orientation(sb.side)
        self.sync()
        sb.installEventFilter(self)
        self.show()
        return True

    def detach(self):
        sb = self.sidebar
        if self not in sb._column_order:
            return
        sb.removeEventFilter(self)
        self.slide.stop()
        self.toggle.single_click.stop()
        self.target_extent = -1
        sb.collapsedChanged.disconnect(self.sidebar_collapsed)
        sb.sideChanged.disconnect(self.sync_orientation)
        self.portrait_sidebar.set_drawing_drawer(None)
        sb._column_order.remove(self)
        sb._layout.removeWidget(self)
        self.hide()
        self.setParent(self.editor)
        if self.restore_hidden:
            sb.set_follow_hidden(True)
        if self.restore_collapsed:
            sb.set_collapsed(True, animate=False)

    def sidebar_collapsed(self, collapsed):
        self.restore_hidden = False
        self.restore_collapsed = False
        self.sync(animate=True)
        self.editor.follow_sidebar_collapse(collapsed)

    def toggle_tools(self, _checked):
        self.fully_open = False
        self.manual_extent = None
        self.apply_toggle()

    def finish_drag(self, size):
        self.fully_open = False
        self.manual_extent = size or None
        self.target_extent = -1
        self.toggle.setChecked(bool(size))
        self.sync()

    def toggle_full_extent(self):
        self.manual_extent = None
        sidebar_open = not self.sidebar.collapsed
        already_full = (sidebar_open and self.toggle.isChecked() and
                        (self.fully_open or self.target_extent >= self.full_extent()))
        self.fully_open = not already_full
        self.toggle.setChecked(self.fully_open)
        self.apply_toggle(animate=False)

    def apply_toggle(self, *, animate=True):
        if self.sidebar.collapsed:
            mode = self.editor.layout_variant.value()
            self.toggle.setChecked(True)
            self.sidebar.set_collapsed(False, animate=False)
            self.editor.layout_variant.setValue(mode)
        if not animate:
            self.target_extent = -1
        self.sync(animate=animate)

    def sync_orientation(self, side):
        portrait = side == 'top'
        if portrait == self.portrait:
            return
        self.slide.stop()
        self.target_extent = -1
        self.manual_extent = None
        self.portrait = portrait
        self.setMinimumWidth(0)
        self.setMaximumWidth(16_777_215)
        self.setMinimumHeight(0)
        self.setMaximumHeight(16_777_215)
        self.body.setMinimumSize(0, 0)
        self.body.setMaximumSize(16_777_215, 16_777_215)
        self.toggle.setMinimumSize(0, 0)
        self.toggle.setMaximumSize(16_777_215, 16_777_215)
        self.toggle.single_click.stop()
        self.toggle.press_at = None
        self.toggle.dragging = False
        self.toggle.setDown(False)
        if portrait:
            self.box.setDirection(QBoxLayout.LeftToRight)
            self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            self.toggle.setFixedWidth(18)
            self.toggle.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
            self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
            self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        else:
            self.box.setDirection(QBoxLayout.TopToBottom)
            self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            self.toggle.setFixedHeight(18)
            self.toggle.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.editor.set_portrait_tools(portrait)
        self.sync()

    def extent(self):
        return self.body.width() if self.portrait else self.body.height()

    def set_extent(self, size):
        if self.portrait:
            self.body.setFixedWidth(size)
            width = self.toggle.minimumWidth() + (self.box.spacing() + size if size else 0)
            self.setFixedWidth(width)
        else:
            self.body.setFixedHeight(size)

    def open_extent(self):
        if self.portrait:
            margins = self.sidebar._layout.contentsMargins()
            width = self.sidebar.width() - margins.left() - margins.right()
            return max(0, min(340, max(238, round(width * 0.53)), width - 96))
        height = self.sidebar.window().height()
        limit = min(480, height * 2 // 5)
        return max(80, limit) + self.actions.sizeHint().height() + self.body.layout().spacing()

    def full_extent(self):
        sidebar = self.sidebar
        panel = self.scroll.widget()
        standard = self.open_extent()
        if self.portrait:
            margins = sidebar._layout.contentsMargins()
            width = sidebar._column.width() - margins.left() - margins.right()
            available = width - self.toggle.minimumWidth() - self.box.spacing() - 64
            content = panel.sizeHint().width()
        else:
            # Use the two outer widgets' allocated heights. The body can already
            # have its new fixed height while the follow list still has its old one.
            combined_height = self.height() + sidebar.scroll.height()
            available = combined_height - self.toggle.height() - self.box.spacing() - 96
            tools = max(panel.sizeHint().height(), panel.layout().heightForWidth(self.scroll.viewport().width()))
            content = tools + self.actions.sizeHint().height() + self.body.layout().spacing()
        return max(standard, min(content, available))

    def sync(self, animate=False):
        if self.toggle.dragging:
            return
        sb = self.sidebar
        if self.portrait:
            self.setFixedHeight(26 if sb.collapsed else sb.scroll.minimumHeight())
        expanded = self.toggle.isChecked() and not sb.collapsed
        label = '收起绘制工具' if expanded else '展开绘制工具'
        self.toggle.setToolTip(label + ' · 双击完全展开或收起')
        self.toggle.setAccessibleName(label)
        target = 0
        if expanded:
            if self.fully_open:
                target = self.full_extent()
            elif self.manual_extent is not None:
                target = min(self.manual_extent, self.full_extent())
            else:
                target = self.open_extent()
        if target == self.target_extent:
            return
        current = self.extent() if not self.body.isHidden() else 0
        self.target_extent = target
        self.slide.stop()
        if animate and current != target and motion.enabled():
            self.body.show()
            self.slide.setStartValue(current)
            self.slide.setEndValue(target)
            self.slide.start()
        else:
            self.set_extent(target)
            self.body.setVisible(expanded)

    def eventFilter(self, watched, event):
        if watched is self.sidebar and event.type() == QEvent.Resize:
            self.sync()
        elif watched is self.scroll.widget() and event.type() == QEvent.LayoutRequest and self.fully_open:
            self.sync(animate=self.slide.state() == QAbstractAnimation.Running)
        return super().eventFilter(watched, event)
