"""Collapsible wall drawing tools hosted beside the account row during editing."""
from PySide6.QtCore import QEvent, Qt, QVariantAnimation
from PySide6.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QSizePolicy, QVBoxLayout

from .ui import ActionButton
from . import motion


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
        self.footer = QHBoxLayout(self.actions)
        self.footer.setContentsMargins(0, 0, 0, 0)
        body.addWidget(self.actions)
        self.toggle = ActionButton()
        self.toggle.setAccessibleName('展开或收起绘制工具')
        self.toggle.setCheckable(True)
        self.toggle.setChecked(True)
        self.toggle.clicked.connect(self.toggle_tools)
        box.addWidget(self.toggle)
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

    def sync(self, animate=False):
        sb = self.sidebar
        expanded = self.toggle.isChecked() and not sb.collapsed
        self.toggle.setText('绘制' if sb.collapsed else ('收起绘制工具 ▾' if expanded else '展开绘制工具 ▴'))
        target = 0
        if expanded:
            # Reserve space above the drawer for draggable follow cards.
            height = sb.window().height()
            limit = min(200, height // 5) if sb.side == 'top' else min(480, height * 2 // 5)
            self.scroll.setFixedHeight(max(80, limit))
            target = self.scroll.height() + self.actions.sizeHint().height() + self.body.layout().spacing()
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
